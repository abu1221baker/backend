from django.db import models
from rest_framework import viewsets, status, permissions, parsers
from rest_framework.response import Response
from rest_framework.decorators import action
from .models import ChatRoom, Message, Attachment, CallLog
from .serializers import ChatRoomSerializer, MessageSerializer, AttachmentSerializer, CallLogSerializer

class CallLogViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = CallLogSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        queryset = CallLog.objects.filter(
            models.Q(caller=self.request.user) | models.Q(receiver=self.request.user)
        ).distinct()
        
        room_id = self.request.query_params.get('room_id')
        if room_id:
            queryset = queryset.filter(room_id=room_id)
            
        return queryset


class AttachmentViewSet(viewsets.ModelViewSet):
    serializer_class = AttachmentSerializer
    permission_classes = [permissions.IsAuthenticated]
    parser_classes = (parsers.MultiPartParser, parsers.FormParser)


    def get_queryset(self):
        return Attachment.objects.filter(message__room__participants=self.request.user)

    def perform_create(self, serializer):
        from asgiref.sync import async_to_sync
        from channels.layers import get_channel_layer
        from .serializers import MessageSerializer
        
        room_id = self.request.data.get('room_id')
        message_id = self.request.data.get('message_id')
        
        if room_id:
            # Create a new message for this attachment
            room = ChatRoom.objects.get(id=room_id, participants=self.request.user)
            message = Message.objects.create(
                room=room,
                sender=self.request.user,
                content=""
            )
            attachment = serializer.save(message=message)
            
            # Broadcast the message with attachment
            channel_layer = get_channel_layer()
            message_data = MessageSerializer(message, context={'request': self.request}).data
            
            async_to_sync(channel_layer.group_send)(
                f'chat_{room_id}',
                {
                    'type': 'chat_message',
                    'message': message_data
                }
            )
        elif message_id:
            message = Message.objects.get(id=message_id, room__participants=self.request.user)
            serializer.save(message=message)


class ChatRoomViewSet(viewsets.ModelViewSet):
    serializer_class = ChatRoomSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return ChatRoom.objects.filter(participants=self.request.user)

    def create(self, request, *args, **kwargs):
        # Prevent creating multiple rooms for the same pair of participants (for 1-on-1)
        participant_ids = request.data.get('participant_ids', [])
        if len(participant_ids) == 1: # Assuming current user + 1 other
            other_user_id = participant_ids[0]
            existing_room = ChatRoom.objects.filter(
                participants=self.request.user
            ).filter(participants=other_user_id).first()
            
            if existing_room:
                serializer = self.get_serializer(existing_room)
                return Response(serializer.data, status=status.HTTP_200_OK)
        
        # Add current user to participants if not present
        if request.user.id not in participant_ids:
            participant_ids.append(request.user.id)
            request.data['participant_ids'] = participant_ids

        return super().create(request, *args, **kwargs)

class MessageViewSet(viewsets.ModelViewSet):
    serializer_class = MessageSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        room_id = self.request.query_params.get('room_id')
        if room_id:
            return Message.objects.filter(room_id=room_id, room__participants=self.request.user)
        return Message.objects.none()

    def perform_create(self, serializer):
        serializer.save(sender=self.request.user)

    @action(detail=False, methods=['post'])
    def mark_as_read(self, request):
        room_id = request.data.get('room_id')
        if room_id:
            Message.objects.filter(
                room_id=room_id, 
                room__participants=self.request.user
            ).exclude(sender=self.request.user).update(is_read=True)
            return Response(status=status.HTTP_200_OK)
        return Response(status=status.HTTP_400_BAD_REQUEST)
