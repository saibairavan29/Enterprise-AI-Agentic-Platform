from rest_framework import serializers
from .models import AssistantSession, AssistantMessage

class AssistantMessageSerializer(serializers.ModelSerializer):
    class Meta:
        model = AssistantMessage
        fields = [
            'id', 'session', 'role', 'content', 'intent_category',
            'retrieval_method', 'response_levels', 'kg_path', 'evidence_chunks',
            'knowledge_paths', 'sources', 'model_used', 'latency_seconds', 'created_at'
        ]
        read_only_fields = ['id', 'created_at']


class AssistantSessionSerializer(serializers.ModelSerializer):
    messages = serializers.SerializerMethodField()
    active_file_context = serializers.SerializerMethodField()

    class Meta:
        model = AssistantSession
        fields = ['id', 'user', 'title', 'active_file_context', 'messages', 'created_at', 'updated_at']
        read_only_fields = ['id', 'user', 'created_at', 'updated_at']

    def get_messages(self, obj):
        qs = obj.messages.exclude(role='system').order_by('created_at', 'id')
        return AssistantMessageSerializer(qs, many=True).data

    def get_active_file_context(self, obj):
        from .views import get_session_active_file_context
        return get_session_active_file_context(obj, getattr(obj, 'user', None))


class AssistantSessionListSerializer(serializers.ModelSerializer):
    message_count = serializers.SerializerMethodField()
    active_file_context = serializers.SerializerMethodField()

    class Meta:
        model = AssistantSession
        fields = ['id', 'title', 'message_count', 'active_file_context', 'created_at', 'updated_at']
        read_only_fields = ['id', 'created_at', 'updated_at']

    def get_message_count(self, obj):
        return obj.messages.exclude(role='system').count()

    def get_active_file_context(self, obj):
        from .views import get_session_active_file_context
        return get_session_active_file_context(obj, getattr(obj, 'user', None))

