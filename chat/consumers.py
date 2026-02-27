import json
from channels.generic.websocket import AsyncWebsocketConsumer
from channels.db import database_sync_to_async
from .models import ChatRoom, Message, CallLog
from django.utils import timezone
import asyncio
from .serializers import MessageSerializer

class ChatConsumer(AsyncWebsocketConsumer):
    # ... (existing ChatConsumer code unchanged)
    async def connect(self):
        self.room_id = self.scope['url_route']['kwargs']['room_id']
        self.room_group_name = f'chat_{self.room_id}'
        self.user = self.scope['user']

        if self.user.is_anonymous:
            await self.close()
            return

        # Check if user is participant of the room
        if not await self.is_participant(self.user, self.room_id):
            await self.close()
            return

        await self.channel_layer.group_add(
            self.room_group_name,
            self.channel_name
        )
        await self.accept()

    async def disconnect(self, close_code):
        await self.channel_layer.group_discard(
            self.room_group_name,
            self.channel_name
        )

    async def receive(self, text_data):
        data = json.loads(text_data)
        message_content = data.get('content')

        if message_content:
            message = await self.save_message(self.user, self.room_id, message_content)
            
            # Broadcast message to room group
            await self.channel_layer.group_send(
                self.room_group_name,
                {
                    'type': 'chat_message',
                    'message': message
                }
            )

    async def chat_message(self, event):
        message = event['message']
        await self.send(text_data=json.dumps(message))

    @database_sync_to_async
    def is_participant(self, user, room_id):
        return ChatRoom.objects.filter(id=room_id, participants=user).exists()

    @database_sync_to_async
    def save_message(self, user, room_id, content):
        room = ChatRoom.objects.get(id=room_id)
        msg = Message.objects.create(room=room, sender=user, content=content)
        # Update room's updated_at timestamp
        room.save() 
        return MessageSerializer(msg).data


class CallConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        self.user = self.scope['user']
        if self.user.is_anonymous:
            await self.close()
            return

        # Personal signaling group
        self.user_group_name = f'user_call_{self.user.id}'
        await self.channel_layer.group_add(
            self.user_group_name,
            self.channel_name
        )

        self.room_id = self.scope['url_route']['kwargs'].get('room_id')
        self.room_group_name = f'call_{self.room_id}' if self.room_id and self.room_id != 'global' else None
        
        if self.room_group_name:
            await self.channel_layer.group_add(
                self.room_group_name,
                self.channel_name
            )

        self.active_calls = {} # To keep track of call timers and IDs
        await self.accept()

    async def disconnect(self, close_code):
        await self.channel_layer.group_discard(
            self.user_group_name,
            self.channel_name
        )
        if self.room_group_name:
            await self.channel_layer.group_discard(
                self.room_group_name,
                self.channel_name
            )
        
        # Cleanup any pending timers if disconnected
        for call_id, call_info in self.active_calls.items():
            timer = call_info.get('timer')
            if timer:
                timer.cancel()

    async def receive(self, text_data):
        data = json.loads(text_data)
        msg_type = data.get('type')
        target_id = data.get('targetId')
        
        if msg_type == 'call_offer':
            await self.handle_call_offer(data)
        elif msg_type == 'call_answer':
            await self.handle_call_answer(data)
        elif msg_type == 'call_reject':
            await self.handle_call_reject(data)
        elif msg_type == 'call_end':
            await self.handle_call_end(data)

        # Forward signaling messages as before
        if target_id:
            target_group = f'user_call_{target_id}'
            await self.channel_layer.group_send(
                target_group,
                {
                    'type': 'signal_message',
                    'message': data
                }
            )

    async def handle_call_offer(self, data):
        target_id = data.get('targetId')
        call_type = data.get('callType', 'voice')
        room_id = data.get('roomId', 'unknown')
        
        # Create CallLog entry
        call_log = await self.create_call_log(self.user.id, target_id, room_id, call_type)
        data['callLogId'] = call_log.id
        
        # Notify caller of the call log ID so they can update it later
        await self.send(text_data=json.dumps({
            'type': 'call_log_created',
            'callLogId': call_log.id
        }))
        
        # Start missed call timer (30 seconds)
        timer = asyncio.create_task(self.missed_call_timeout(call_log.id, target_id))
        self.active_calls[call_log.id] = {
            'timer': timer,
            'answered': False
        }

    async def handle_call_answer(self, data):
        call_log_id = data.get('callLogId')
        if call_log_id in self.active_calls:
            self.active_calls[call_log_id]['timer'].cancel()
            self.active_calls[call_log_id]['answered'] = True
        
        if call_log_id:
            await self.update_call_status(call_log_id, 'ongoing')

    async def handle_call_reject(self, data):
        call_log_id = data.get('callLogId')
        if call_log_id in self.active_calls:
            self.active_calls[call_log_id]['timer'].cancel()
            del self.active_calls[call_log_id]
        
        if call_log_id:
            await self.update_call_status(call_log_id, 'rejected')

    async def handle_call_end(self, data):
        call_log_id = data.get('callLogId')
        is_answered = False
        if call_log_id in self.active_calls:
            is_answered = self.active_calls[call_log_id].get('answered', False)
            self.active_calls[call_log_id]['timer'].cancel()
            del self.active_calls[call_log_id]
        
        if call_log_id:
            status = 'completed' if is_answered else 'cancelled'
            await self.update_call_status(call_log_id, status)

    async def missed_call_timeout(self, call_log_id, target_id):
        await asyncio.sleep(30)
        await self.update_call_status(call_log_id, 'missed')
        
        # Optionally notify both parties about the missed call timeout
        # This could be used by the frontend to stop the ringing UI
        await self.channel_layer.group_send(
            self.user_group_name,
            {
                'type': 'signal_message',
                'message': {'type': 'call_timeout', 'callLogId': call_log_id}
            }
        )
        target_group = f'user_call_{target_id}'
        await self.channel_layer.group_send(
            target_group,
            {
                'type': 'signal_message',
                'message': {'type': 'call_timeout', 'callLogId': call_log_id}
            }
        )

    async def signal_message(self, event):
        message = event['message']
        msg_type = message.get('type')
        
        # If we are the caller and we receive an answer/reject/end, cleanup our timer
        if msg_type in ['call_answer', 'call_reject', 'call_end']:
            call_log_id = message.get('callLogId')
            if call_log_id in self.active_calls:
                if msg_type == 'call_answer':
                    self.active_calls[call_log_id]['answered'] = True
                
                timer = self.active_calls[call_log_id].get('timer')
                if timer:
                    timer.cancel()
                
                if msg_type in ['call_reject', 'call_end']:
                    del self.active_calls[call_log_id]

        if str(message.get('from')) != str(self.user.id):
            await self.send(text_data=json.dumps(message))

    @database_sync_to_async
    def create_call_log(self, caller_id, receiver_id, room_id, call_type):
        return CallLog.objects.create(
            caller_id=caller_id,
            receiver_id=receiver_id,
            room_id=room_id,
            call_type=call_type,
            status='ongoing'
        )

    @database_sync_to_async
    def update_call_status(self, call_log_id, status):
        try:
            call_log = CallLog.objects.get(id=call_log_id)
            if call_log.status == 'completed' or call_log.status == 'missed' or call_log.status == 'rejected':
                return # Already ended
            
            call_log.status = status
            call_log.ended_at = timezone.now()
            
            if status == 'completed':
                delta = call_log.ended_at - call_log.started_at
                call_log.duration = int(delta.total_seconds())
            
            call_log.save()
        except CallLog.DoesNotExist:
            pass

    @database_sync_to_async
    def is_participant(self, user, room_id):
        return ChatRoom.objects.filter(id=room_id, participants=user).exists()
