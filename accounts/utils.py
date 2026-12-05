from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import UploadedFile
from django.core.paginator import Paginator
from django.utils.dateparse import parse_date
from django.utils.http import url_has_allowed_host_and_scheme


def validate_upload_size(file, max_mb=2):
    if isinstance(file, UploadedFile) and file.size > max_mb * 1024 * 1024:
        raise ValidationError(f'File too large. Maximum size is {max_mb} MB.')
    return file


def paginate(request, queryset, per_page=10):
    page = Paginator(queryset, per_page).get_page(request.GET.get('page'))
    params = request.GET.copy()
    params.pop('page', None)
    return page, params.urlencode()


def safe_date(value):
    try:
        return parse_date(value or '')
    except ValueError:
        return None


def safe_next(request, default):
    nxt = request.POST.get('next') or request.GET.get('next')
    if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()},
                                               require_https=request.is_secure()):
        return nxt
    return default