from rest_framework import serializers
from .models import ChatRoom, Message, Attachment, CallLog
from accounts.serializers import UserSerializer

class AttachmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Attachment
        fields = ('id', 'file', 'file_type', 'file_size', 'created_at')

class MessageSerializer(serializers.ModelSerializer):
    sender_email = serializers.EmailField(source='sender.email', read_only=True)
    attachments = AttachmentSerializer(many=True, read_only=True)

    class Meta:
        model = Message
        fields = ('id', 'room', 'sender', 'sender_email', 'content', 'attachments', 'timestamp', 'is_read')
        read_only_fields = ('id', 'sender', 'timestamp')


class ChatRoomSerializer(serializers.ModelSerializer):
    participants = UserSerializer(many=True, read_only=True)
    last_message = serializers.SerializerMethodField()
    participant_ids = serializers.ListField(
        child=serializers.IntegerField(), write_only=True
    )

    class Meta:
        model = ChatRoom
        fields = ('id', 'participants', 'participant_ids', 'last_message', 'created_at', 'updated_at')

    def get_last_message(self, obj):
        last_msg = obj.messages.last()
        if last_msg:
            return MessageSerializer(last_msg).data
        return None

    def create(self, validated_data):
        participant_ids = validated_data.pop('participant_ids')
        room = ChatRoom.objects.create()
        room.participants.set(participant_ids)
        return room

class CallLogSerializer(serializers.ModelSerializer):
    caller_email = serializers.EmailField(source='caller.email', read_only=True)
    receiver_email = serializers.EmailField(source='receiver.email', read_only=True)
    caller_details = UserSerializer(source='caller', read_only=True)
    receiver_details = UserSerializer(source='receiver', read_only=True)

    class Meta:
        model = CallLog
        fields = (
            'id', 'caller', 'receiver', 'caller_email', 'receiver_email',
            'caller_details', 'receiver_details', 'room_id', 'call_type',
            'status', 'started_at', 'ended_at', 'duration'
        )
        read_only_fields = ('id', 'started_at')
