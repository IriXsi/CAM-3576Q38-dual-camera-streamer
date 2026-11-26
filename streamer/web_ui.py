"""
Embedded responsive HTML5/CSS3 Web Dashboard with multi-layout grid and dual audio controls.
"""

from typing import Dict, Optional


def generate_dashboard_html(
    stores: Dict[str, object],
    audio_cfg: Dict[str, dict],
    auth_token: Optional[str] = None,
) -> bytes:
    """Generates a responsive dark-mode surveillance and streaming console."""
    token_query = f"?token={auth_token}" if auth_token else ""

    panel_list = []
    for name, store in stores.items():
        label = audio_cfg.get(name, {}).get("label", name.upper())
        is_online = getattr(store, "is_online", True)
        status_text = f"{store.width}x{store.height} @ {store.fps:.1f} FPS" if is_online else "OFFLINE"
        status_class = "cam-meta online" if is_online else "cam-meta offline"

        panel_list.append(
            f"<div class='panel' id='panel-{name}'>"
            f"  <div class='panel-header'>"
            f"    <span class='cam-name'>{name.upper()} ({label})</span>"
            f"    <span class='{status_class}'>{status_text}</span>"
            f"  </div>"
            f"  <div class='viewport'>"
            f"    <img src='/stream/{name}{token_query}' class='stream-img' alt='{name}' />"
            f"  </div>"
            f"  <div class='audio-bar'>"
            f"    <button class='btn mute-btn' id='mute-{name}' onclick=\"toggleMute('{name}')\">Mute</button>"
            f"    <audio id='aud-{name}' src='/audio/{name}{token_query}' controls autoplay playsinline></audio>"
            f"    <span id='astat-{name}' class='astat'>Starting...</span>"
            f"  </div>"
            f"</div>"
        )

    panels = "".join(panel_list)

    html = f"""<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <title>Firefly CAM-3576Q38 Dual-Camera &amp; Audio Streamer</title>
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    html, body {{
      width: 100vw; height: 100vh; overflow: hidden;
      background: #0d0d0d; color: #eee;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    }}
    .app {{ display: flex; flex-direction: column; width: 100vw; height: 100vh; }}
    .topbar {{
      height: 44px; background: #181818; border-bottom: 1px solid #282828;
      display: flex; align-items: center; justify-content: space-between; padding: 0 16px; gap: 8px;
    }}
    .title {{ font-size: 13px; font-weight: 700; color: #00ff88; letter-spacing: 0.5px; }}
    .badge {{ background: #222; border: 1px solid #333; padding: 2px 6px; border-radius: 3px; font-size: 10px; color: #aaa; margin-left: 8px; }}
    .btn-group {{ display: flex; gap: 6px; flex-wrap: wrap; }}
    .btn {{
      background: #252525; border: 1px solid #383838; color: #ccc;
      padding: 4px 10px; border-radius: 4px; font-size: 12px; cursor: pointer; transition: all 0.15s ease;
    }}
    .btn:hover, .btn.active {{ background: #00ff88; color: #000; font-weight: 600; }}
    .btn.muted {{ background: #b91c1c; border-color: #ef4444; color: #fff; font-weight: 600; }}
    .container {{ flex: 1; display: flex; flex-direction: row; min-height: 0; padding: 8px; gap: 8px; }}
    .panel {{
      flex: 1; display: flex; flex-direction: column; min-width: 0; min-height: 0;
      background: #141414; border: 1px solid #282828; border-radius: 6px; overflow: hidden;
    }}
    .panel-header {{
      height: 34px; padding: 0 12px; background: #1c1c1c; border-bottom: 1px solid #2a2a2a;
      display: flex; justify-content: space-between; align-items: center; font-size: 12px; font-weight: 600;
    }}
    .cam-name {{ color: #00ff88; }}
    .cam-meta {{ font-size: 12px; }}
    .cam-meta.online {{ color: #888; }}
    .cam-meta.offline {{ color: #ef4444; font-weight: bold; }}
    .viewport {{
      flex: 1; min-height: 0; min-width: 0; display: flex;
      align-items: center; justify-content: center; background: #000;
    }}
    .stream-img {{ max-width: 100%; max-height: 100%; width: auto; height: auto; object-fit: contain; display: block; }}
    .audio-bar {{
      padding: 6px 10px; background: #191919; border-top: 1px solid #282828;
      display: flex; align-items: center; gap: 8px;
    }}
    .mute-btn {{ min-width: 72px; text-align: center; }}
    audio {{ flex: 1; height: 28px; }}
    .astat {{ font-size: 11px; color: #94a3b8; white-space: nowrap; }}
  </style>
</head>
<body>
  <div class="app">
    <div class="topbar">
      <div style="display:flex; align-items:center;">
        <span class="title">FIREFLY CAM-3576Q38 DUAL-STREAMER</span>
        <span class="badge">Rockchip RK3576 SBC Demo</span>
      </div>
      <div class="btn-group">
        <button class="btn active" id="btn-side" onclick="setLayout('side')">Side-by-Side</button>
        <button class="btn" id="btn-stack" onclick="setLayout('stack')">Top &amp; Bottom</button>
        <button class="btn" id="btn-mipi" onclick="setLayout('mipi')">MIPI Only</button>
        <button class="btn" id="btn-usb" onclick="setLayout('usb')">USB Only</button>
        <button class="btn" onclick="startAllAudio()">Restart Audio</button>
        <button class="btn" onclick="stopAllAudio()">Stop Audio</button>
      </div>
    </div>
    <div class="container" id="cam-container">{panels}</div>
  </div>
  <script>
    const tokenQuery = "{token_query}";

    function setLayout(mode) {{
      const c = document.getElementById('cam-container');
      const pMipi = document.getElementById('panel-mipi');
      const pUsb = document.getElementById('panel-usb');
      document.querySelectorAll('.topbar .btn').forEach(b => b.classList.remove('active'));
      if (mode === 'side') {{
        c.style.flexDirection = 'row';
        if (pMipi) pMipi.style.display = 'flex';
        if (pUsb) pUsb.style.display = 'flex';
        document.getElementById('btn-side').classList.add('active');
      }} else if (mode === 'stack') {{
        c.style.flexDirection = 'column';
        if (pMipi) pMipi.style.display = 'flex';
        if (pUsb) pUsb.style.display = 'flex';
        document.getElementById('btn-stack').classList.add('active');
      }} else if (mode === 'mipi') {{
        if (pMipi) pMipi.style.display = 'flex';
        if (pUsb) pUsb.style.display = 'none';
        document.getElementById('btn-mipi').classList.add('active');
      }} else if (mode === 'usb') {{
        if (pMipi) pMipi.style.display = 'none';
        if (pUsb) pUsb.style.display = 'flex';
        document.getElementById('btn-usb').classList.add('active');
      }}
    }}

    function updateMuteButton(name) {{
      const aud = document.getElementById('aud-' + name);
      const btn = document.getElementById('mute-' + name);
      const st = document.getElementById('astat-' + name);
      if (!aud || !btn) return;
      if (aud.muted) {{
        btn.textContent = 'Unmute';
        btn.classList.add('muted');
        if (st) st.textContent = 'Muted';
      }} else {{
        btn.textContent = 'Mute';
        btn.classList.remove('muted');
        if (st && !aud.paused) st.textContent = 'Playing';
      }}
    }}

    function toggleMute(name) {{
      const aud = document.getElementById('aud-' + name);
      if (!aud) return;
      aud.muted = !aud.muted;
      if (!aud.muted && aud.paused) {{
        aud.play().catch(() => {{}});
      }}
      updateMuteButton(name);
    }}

    function hookAudio(name) {{
      const aud = document.getElementById('aud-' + name);
      const st = document.getElementById('astat-' + name);
      if (!aud || !st) return;
      aud.addEventListener('playing', () => {{
        st.textContent = aud.muted ? 'Muted' : 'Playing';
        updateMuteButton(name);
      }});
      aud.addEventListener('pause', () => st.textContent = 'Paused');
      aud.addEventListener('waiting', () => st.textContent = 'Buffering...');
      aud.addEventListener('volumechange', () => updateMuteButton(name));
      aud.addEventListener('error', () => st.textContent = 'Audio error');
    }}

    function autoStartAudio() {{
      ['mipi', 'usb'].forEach(name => {{
        const aud = document.getElementById('aud-' + name);
        const st = document.getElementById('astat-' + name);
        if (!aud) return;
        aud.muted = false;
        updateMuteButton(name);
        aud.play().catch(() => {{
          if (st) st.textContent = 'Click anywhere to enable audio';
        }});
      }});
    }}

    function startAllAudio() {{
      ['mipi', 'usb'].forEach(name => {{
        const aud = document.getElementById('aud-' + name);
        if (!aud) return;
        const delim = tokenQuery ? '&' : '?';
        aud.src = '/audio/' + name + tokenQuery + delim + 't=' + Date.now();
        aud.muted = false;
        updateMuteButton(name);
        aud.play().catch(() => {{}});
      }});
    }}

    function stopAllAudio() {{
      document.querySelectorAll('audio').forEach(a => {{
        a.pause();
      }});
    }}

    hookAudio('mipi');
    hookAudio('usb');

    window.addEventListener('DOMContentLoaded', () => {{
      autoStartAudio();
      const unlock = () => {{
        ['mipi', 'usb'].forEach(name => {{
          const aud = document.getElementById('aud-' + name);
          if (aud && aud.paused) {{
            aud.play().catch(() => {{}});
          }}
        }});
        document.removeEventListener('click', unlock);
      }};
      document.addEventListener('click', unlock);
    }});
  </script>
</body>
</html>"""
    return html.encode("utf-8")
