"""Serve one APK on the LAN and print a QR code the phone can scan to download it.

    python serve_apk.py <apk path> [port]
Only the copied APK and a small page are served (from F:\\android_work\\apk_share), nothing else on the PC."""
import http.server
import shutil
import socket
import sys
from pathlib import Path

sys.path.insert(0, r'F:\android_work\pytools')
import qrcode  # noqa: E402

apk = Path(sys.argv[1])
port = int(sys.argv[2]) if len(sys.argv) > 2 else 8090
share = Path(r'F:\android_work\apk_share')
share.mkdir(exist_ok=True)
for old in share.iterdir():
    old.unlink()
name = 'bbd-smart-scheduler-dev.apk'
shutil.copy2(apk, share / name)
size = (share / name).stat().st_size / 1024 / 1024
(share / 'index.html').write_text(f'''<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
<title>BBD Smart Scheduler (development build)</title>
<body style="font-family:sans-serif;padding:24px;max-width:480px;margin:auto">
<h2>BBD Smart Scheduler</h2><p>Development build for testing ({size:.0f} MB).</p>
<p><a href="{name}" style="display:block;background:#0B2A5B;color:#fff;padding:16px;border-radius:12px;text-align:center;text-decoration:none;font-size:18px">Download APK</a></p>
<p>After download: open the file and tap Install. If asked, allow installs from this source.</p></body>''', encoding='utf-8')

s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.connect(('10.255.255.255', 1))
ip = s.getsockname()[0]
s.close()
url = f'http://{ip}:{port}/'
qr = qrcode.QRCode(border=2)
qr.add_data(url)
qr.make(fit=True)
qr.print_ascii(invert=True)
import qrcode.image.svg  # noqa: E402
qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage).save(str(Path(r'F:\android_work\apk_qr.svg')))
print(f'\nScan to download: {url}  ({size:.0f} MB)\nQR image: F:\\android_work\\apk_qr.svg\n', flush=True)


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(share), **kwargs)

    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map, '.apk': 'application/vnd.android.package-archive'}


http.server.ThreadingHTTPServer(('0.0.0.0', port), Handler).serve_forever()
