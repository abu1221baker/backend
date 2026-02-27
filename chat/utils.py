import os
import uuid
from django.utils.timezone import now

def attachment_file_path(instance, filename):
    ext = filename.split('.')[-1]
    filename = f"{uuid.uuid4()}.{ext}"
    return os.path.join('attachments', now().strftime('%Y/%m/%d'), filename)
