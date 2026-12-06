import pathlib
import re

MAX_FILES = 5
MAX_FILE_MB = 10


def test_nginx_body_limit_fits_five_max_size_attachments():
    conf = pathlib.Path("infra/nginx/nginx.conf").read_text()
    m = re.search(r"^\s*client_max_body_size\s+(\d+)m;", conf, re.MULTILINE)
    assert m, "thiếu client_max_body_size dạng <số>m"
    assert int(m.group(1)) >= MAX_FILES * MAX_FILE_MB + 1
