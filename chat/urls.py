from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import ChatRoomViewSet, MessageViewSet, AttachmentViewSet, CallLogViewSet

router = DefaultRouter()
router.register(r'rooms', ChatRoomViewSet, basename='room')
router.register(r'messages', MessageViewSet, basename='message')
router.register(r'attachments', AttachmentViewSet, basename='attachment')
router.register(r'call-logs', CallLogViewSet, basename='call-log')


urlpatterns = [
    path('', include(router.urls)),
]
