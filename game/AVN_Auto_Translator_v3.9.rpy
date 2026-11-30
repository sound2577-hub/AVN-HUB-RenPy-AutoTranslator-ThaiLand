# ==============================================================================
# REN'PY AUTO TRANSLATOR v3.9 CLEAN-SCAN [THAI VER] (NO-H-BTN + SCAN FX + SAFE ISOLATED)
# Tác giả: Con vẹt admin AVN HUB (Agentsonic)
# Tương thích: Ren'Py 8.x (Python 3) - PC (Windows/Linux/Mac) & Android (JoiPlay)
# ==============================================================================

init 999 python hide:
    import builtins
    import urllib.request
    import urllib.parse
    import urllib.error
    import threading
    import queue
    import ssl
    import json
    import time
    import re
    import os

    # --- CẤU HÌNH ---
    AUTO_TRANS_ENABLED = True
    REFRESH_FX_ENABLED = True  # Bật/tắt hiệu ứng quét khi cập nhật màn hình
    REFRESH_COOLDOWN = 0.25    # Giãn cách tối thiểu giữa 2 lần quét/vẽ lại (giây)
    TARGET_LANG = "th"
    NUM_WORKERS = 6
    BATCH_MAX_ITEMS = 8
    BATCH_WAIT_SEC = 0.035
    API_TIMEOUT = 4
    CACHE_SAVE_INTERVAL = 2.0

    _LIST_T = (builtins.list, list)
    _DICT_T = (builtins.dict, dict)
    _STR_T = (builtins.str, str)

    CUSTOM_FONT = None
    for fpath in ("fonts/thailandfont.ttf", "font/thailandfont.ttf", "thailandfont.ttf"):
        if renpy.loadable(fpath):
            CUSTOM_FONT = fpath
            break

    CACHE_FILE = os.path.join(config.gamedir, "auto_trans_cache.json")
    ERROR_LOG = os.path.join(config.gamedir, "auto_trans_error.log")
    SSL_CTX = ssl._create_unverified_context()

    ENDPOINTS = [
        ("chrome_c5", "https://clients5.google.com/translate_a/t?client=dict-chrome-ex&sl=auto&tl=" + TARGET_LANG + "&q="),
        ("chrome_gapi", "https://translate.googleapis.com/translate_a/single?client=dict-chrome-ex&sl=auto&tl=" + TARGET_LANG + "&dt=t&q="),
        ("gtx", "https://translate.googleapis.com/translate_a/single?client=gtx&sl=auto&tl=" + TARGET_LANG + "&dt=t&q="),
    ]
    endpoint_cooldown = [0.0] * len(ENDPOINTS)

    state = {
        "rr_index": 0,
        "cache_dirty": False,
        "needs_refresh": False,
        "last_refresh": 0.0,
    }

    rr_lock = threading.Lock()
    cache_lock = threading.Lock()
    trans_cache = {}
    pending_set = set()
    failed_cache = set()
    trans_queue = queue.Queue()

    if os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                trans_cache = json.load(f)
        except Exception:
            trans_cache = {}

    TH_CHARS_RE = re.compile(r'[\u0e00-\u0e7f]')
    HAS_LETTERS_RE = re.compile(r'[a-zA-Z\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]')
    RENPY_TAG_RE = re.compile(r'(\{\{|\[\[|\{[^}]*\}|\[[^\]]*\]|\\n|\\t)')

    def _log_error(msg):
        try:
            with open(ERROR_LOG, "a", encoding="utf-8") as f:
                f.write(str(msg) + "\n")
        except Exception:
            pass

    def _parse_google_json(data):
        if isinstance(data, _STR_T):
            return data
        if isinstance(data, _DICT_T):
            if "sentences" in data and isinstance(data["sentences"], _LIST_T):
                parts = [s.get("trans", "") for s in data["sentences"] if isinstance(s, _DICT_T) and s.get("trans")]
                if parts:
                    return "".join(parts)
            if "translation" in data and isinstance(data["translation"], _STR_T):
                return data["translation"]
            return None
        if isinstance(data, _LIST_T) and data:
            if isinstance(data[0], _STR_T):
                return data[0]
            if isinstance(data[0], _LIST_T) and data[0]:
                if isinstance(data[0][0], _LIST_T):
                    parts = [p[0] for p in data[0] if isinstance(p, _LIST_T) and p and isinstance(p[0], _STR_T)]
                    if parts:
                        return "".join(parts)
                if isinstance(data[0][0], _STR_T):
                    parts = [p[0] for p in data if isinstance(p, _LIST_T) and p and isinstance(p[0], _STR_T)]
                    if parts:
                        return "".join(parts)
        return None

    def _request_endpoint(idx, text):
        name, url_prefix = ENDPOINTS[idx]
        encoded_q = urllib.parse.quote(text)
        req = urllib.request.Request(
            url_prefix + encoded_q,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
        )
        try:
            with urllib.request.urlopen(req, timeout=API_TIMEOUT, context=SSL_CTX) as res:
                raw_text = res.read().decode("utf-8", errors="ignore")
                data = json.loads(raw_text)
                parsed = _parse_google_json(data)
                if parsed:
                    return parsed
                _log_error("Parse Error [" + name + "]: " + raw_text[:180])
        except urllib.error.HTTPError as e:
            if e.code == 429:
                endpoint_cooldown[idx] = time.time() + 90.0
            else:
                endpoint_cooldown[idx] = time.time() + 45.0
            _log_error("HTTP Error [" + name + "]: " + repr(e))
        except Exception as e:
            endpoint_cooldown[idx] = time.time() + 25.0
            _log_error("Net Error [" + name + "]: " + repr(e))
        return None

    def _translate_text(text):
        now = time.time()
        with rr_lock:
            start_idx = state["rr_index"] % 2
            state["rr_index"] = (state["rr_index"] + 1) % 2

        order = [start_idx, 1 - start_idx, 2]
        for idx in order:
            if now < endpoint_cooldown[idx]:
                continue
            result = _request_endpoint(idx, text)
            if result:
                return result
        return None

    def _protect_tags(text):
        tags = []
        def _hide_tag(match):
            tags.append(match.group(0))
            return "__T" + str(len(tags) - 1) + "__"
        protected = RENPY_TAG_RE.sub(_hide_tag, text)
        return protected, tags

    def _restore_tags(translated, tags):
        restored_ok = True
        for i, tag in enumerate(tags):
            pattern = re.compile(r'__\s*T\s*' + str(i) + r'\s*__', re.IGNORECASE)
            if pattern.search(translated):
                translated = pattern.sub(lambda m, t=tag: t, translated, count=1)
            else:
                restored_ok = False
        if not restored_ok:
            translated = re.sub(r'__\s*T\s*\d+\s*__', '', translated, flags=re.IGNORECASE)
            translated = re.sub(r'\{[^}]*\}', '', translated)
        return translated.strip()

    def _save_result(orig_text, translated):
        with cache_lock:
            trans_cache[orig_text] = translated
            state["cache_dirty"] = True
            state["needs_refresh"] = True

    def _process_batch(batch):
        if len(batch) == 1:
            orig = batch[0]
            prot, tags = _protect_tags(orig)
            res = _translate_text(prot)
            if res:
                _save_result(orig, _restore_tags(res, tags))
            else:
                failed_cache.add(orig)
            return

        sep = "\n@@@@@\n"
        protected_list = []
        tags_list = []
        for orig in batch:
            prot, tags = _protect_tags(orig)
            protected_list.append(prot)
            tags_list.append(tags)

        combined = sep.join(protected_list)
        res_combined = _translate_text(combined)

        if res_combined:
            parts = re.split(r'\s*@{3,}\s*', res_combined.strip())
            if len(parts) == len(batch):
                for orig, part, tags in zip(batch, parts, tags_list):
                    _save_result(orig, _restore_tags(part, tags))
                return

        for orig, prot, tags in zip(batch, protected_list, tags_list):
            res = _translate_text(prot)
            if res:
                _save_result(orig, _restore_tags(res, tags))
            else:
                failed_cache.add(orig)

    def _worker_loop():
        while True:
            first_item = trans_queue.get()
            batch = [first_item]
            try:
                deadline = time.time() + BATCH_WAIT_SEC
                while len(batch) < BATCH_MAX_ITEMS:
                    remaining = deadline - time.time()
                    if remaining <= 0:
                        break
                    try:
                        nxt = trans_queue.get(timeout=remaining)
                        batch.append(nxt)
                    except queue.Empty:
                        break

                to_translate = [t for t in batch if t not in trans_cache]
                if to_translate:
                    _process_batch(to_translate)
            except Exception as e:
                _log_error("Worker Error: " + repr(e))
            finally:
                for item in batch:
                    pending_set.discard(item)
                    trans_queue.task_done()

    def _cache_saver_loop():
        while True:
            time.sleep(CACHE_SAVE_INTERVAL)
            if state["cache_dirty"]:
                try:
                    with cache_lock:
                        snapshot = builtins.dict(trans_cache)
                        state["cache_dirty"] = False
                    with open(CACHE_FILE, "w", encoding="utf-8") as f:
                        json.dump(snapshot, f, ensure_ascii=False, indent=2)
                except Exception:
                    pass

    def _force_screen_reload():
        if REFRESH_FX_ENABLED:
            try:
                renpy.store._avn_trans_fx_trigger = time.time()
                renpy.show_screen("_avn_trans_refresh_fx")
            except Exception:
                pass
        try:
            renpy.redraw(-1, 0)
        except Exception:
            pass

    def _main_thread_refresh():
        if state["needs_refresh"]:
            now = time.time()
            if now - state["last_refresh"] >= REFRESH_COOLDOWN:
                state["needs_refresh"] = False
                state["last_refresh"] = now
                _force_screen_reload()

    config.periodic_callbacks.append(_main_thread_refresh)

    worker_threads = [threading.Thread(target=_worker_loop, daemon=True) for _ in range(NUM_WORKERS)]
    for wt in worker_threads:
        wt.start()
    threading.Thread(target=_cache_saver_loop, daemon=True).start()

    def _auto_translate_all(text):
        if not AUTO_TRANS_ENABLED or not text or not isinstance(text, _STR_T):
            return text

        cached = trans_cache.get(text)
        if cached is not None:
            return cached

        stripped = text.strip()
        if not stripped or text in pending_set or text in failed_cache:
            return text

        if TH_CHARS_RE.search(stripped):
            return text

        plain_check = RENPY_TAG_RE.sub('', text).strip()
        if not plain_check or not HAS_LETTERS_RE.search(plain_check):
            return text

        pending_set.add(text)
        trans_queue.put(text)
        return text

    _prev_replace_text = getattr(config, "replace_text", None)

    def _combined_replace_text(text):
        if callable(_prev_replace_text):
            text = _prev_replace_text(text)
        return _auto_translate_all(text)

    config.replace_text = _combined_replace_text

    # ==========================================================================
    # ÉP FONT Ở TẦNG ENGINE (CHẶN MỌI LỆNH NẠP FONT CỦA GAME GỐC)
    # ==========================================================================
    if CUSTOM_FONT:
        try:
            _orig_get_font = renpy.text.font.get_font

            def _forced_get_font(*args, **kwargs):
                if args:
                    args = (CUSTOM_FONT,) + args[1:]
                elif "fn" in kwargs:
                    kwargs["fn"] = CUSTOM_FONT
                return _orig_get_font(*args, **kwargs)

            renpy.text.font.get_font = _forced_get_font
        except Exception as e:
            _log_error("Font Hook Error: " + repr(e))

        for attr in (
            "text_font",
            "name_text_font",
            "interface_text_font",
            "button_text_font",
            "choice_button_text_font",
            "system_font",
            "glyph_font",
        ):
            if hasattr(gui, attr):
                setattr(gui, attr, CUSTOM_FONT)

        style.default.font = CUSTOM_FONT


# ==============================================================================
# HIỆU ỨNG QUÉT MÀN HÌNH KHI CÓ BẢN DỊCH MỚI
# ==============================================================================
default _avn_trans_fx_trigger = 0.0

transform _avn_trans_scan_bar:
    alpha 0.0
    ypos 0.0
    linear 0.10 alpha 0.75 ypos 0.35
    linear 0.18 alpha 0.45 ypos 0.85
    linear 0.10 alpha 0.0 ypos 1.0

transform _avn_trans_screen_flash:
    alpha 0.0
    linear 0.10 alpha 0.16
    linear 0.28 alpha 0.0

screen _avn_trans_refresh_fx():
    zorder 200
    add Solid("#00e5ff22") at _avn_trans_screen_flash
    add Solid("#00f5ff88") xsize 1.0 ysize 4 at _avn_trans_scan_bar
    timer 0.40 action Function(renpy.hide_screen, "_avn_trans_refresh_fx")


# ==============================================================================
# 1. ROLLBACK BUTTON
# Nút lùi một interaction bằng cơ chế Rollback tiêu chuẩn của Ren'Py.
# ==============================================================================

screen _avn_trans_back_button():

    zorder 400

    textbutton "Roll":
        xalign 0.85
        yalign 0.85

        xminimum 52
        yminimum 44

        text_size 30
        text_bold True
        text_color "#FFFFFF"
        text_hover_color "#00E5FF"

        background "#101820CC"
        hover_background "#007F99EE"

        action Rollback()


# ==============================================================================
# 2. PERMANENT CREDIT
# Hiển thị credit nhỏ ở góc dưới bên trái xuyên suốt game.
# ==============================================================================

screen _avn_trans_credit():

    zorder 399

    text "Tác giả mod dịch bởi Con Vẹt AVN Hub (Agentsonic Studio)":
        xalign 0.01
        yalign 0.99

        size 13
        color "#FFFFFF99"
        outlines [(1, "#000000AA", 0, 0)]

        xmaximum 600


# ==============================================================================
# 3. REGISTER OVERLAY SCREENS
# Tự động hiển thị cả Roll Button và Credit trên toàn bộ game.
# ==============================================================================

init 999 python:

    if "_avn_trans_back_button" not in config.overlay_screens:
        config.overlay_screens.append("_avn_trans_back_button")

    if "_avn_trans_credit" not in config.overlay_screens:
        config.overlay_screens.append("_avn_trans_credit")


# ==============================================================================
# END OF AVN HUB UI
# ==============================================================================
