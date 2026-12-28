# YouTube Video Downloader Website

Premium dark-theme website: paste a YouTube link → see title, thumbnail, duration and
available MP4 qualities → download MP4 (144p–4K, merged with audio) or MP3 (192 kbps).
Backend: Python Flask + yt-dlp + ffmpeg. Files go to a temp folder, stream to the user,
then are deleted — nothing is stored long-term.

> ⚖️ **Disclaimer:** Only download videos you own, have rights to, or that are Creative
> Commons licensed. Downloading/distributing copyrighted content without permission may
> violate the law and YouTube's Terms. Personal, lawful use only.

## Features
- YouTube-only URL validation (youtube.com / youtu.be / shorts / live)
- Video info: title, thumbnail, channel, duration, views, quality list with approx sizes
- MP4 download per quality (video+audio merged via ffmpeg), MP3 audio extraction
- Basic per-IP rate limit (default 10 req/min), max duration & file-size caps
- Responsive dark UI, Roman Urdu/English labels

## Run locally
```bash
cd youtube-downloader
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
# ffmpeg must be installed: sudo apt install ffmpeg
python app.py            # http://localhost:8000
```

## Run with Docker
```bash
docker build -t youtube-downloader .
docker run -d --name youtube-downloader -p 8000:8000 --restart unless-stopped youtube-downloader
```

## Deploy on Oracle Ubuntu (systemd + nginx)
```bash
sudo apt update && sudo apt install -y python3-venv ffmpeg nginx
sudo mkdir -p /opt/youtube-downloader
sudo cp -r app.py templates requirements.txt /opt/youtube-downloader/
cd /opt/youtube-downloader
sudo python3 -m venv .venv
sudo .venv/bin/pip install -r requirements.txt
```

`/etc/systemd/system/youtube-downloader.service`:
```ini
[Unit]
Description=YouTube Downloader
After=network.target

[Service]
WorkingDirectory=/opt/youtube-downloader
Environment=PORT=8000
ExecStart=/opt/youtube-downloader/.venv/bin/gunicorn -w 2 --threads 4 --timeout 600 -b 127.0.0.1:8000 app:app
Restart=always
User=ubuntu

[Install]
WantedBy=multi-user.target
```

nginx site (`/etc/nginx/sites-available/youtube-downloader`):
```nginx
server {
    listen 80;
    server_name your-domain.com;
    client_max_body_size 10m;
    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_read_timeout 600s;
        proxy_send_timeout 600s;
    }
}
```
```bash
sudo ln -s /etc/nginx/sites-available/youtube-downloader /etc/nginx/sites-enabled/
sudo systemctl daemon-reload
sudo systemctl enable --now youtube-downloader
sudo nginx -t && sudo systemctl reload nginx
# HTTPS (free): sudo apt install certbot python3-certbot-nginx && sudo certbot --nginx
```
Open port 80/443 in Oracle Cloud security list + `sudo ufw allow 80,443/tcp` if ufw is on.
Note: on a 2 CPU / 12 GB instance, 2 gunicorn workers × 4 threads is comfortable;
large merges are CPU/disk heavy, so keep `MAX_FILESIZE_MB` sensible.

## Configuration (.env / environment)
| Variable | Default | Meaning |
|---|---|---|
| `PORT` | 8000 | App port |
| `MAX_DURATION_SECONDS` | 7200 | Longest video allowed |
| `MAX_FILESIZE_MB` | 500 | Max download size |
| `RATE_LIMIT_PER_MINUTE` | 10 | Requests per IP per minute |

## API
- `GET /` — homepage
- `GET /healthz` — `{"ok": true}`
- `POST /api/info` `{"url": "..."}` → title, thumbnail, duration, qualities[]
- `POST /api/download` `{"url": "...", "kind": "mp4", "height": 720}` or `{"kind": "mp3"}` → file

Developed by Engr. Nisar Ahmed Katyar
