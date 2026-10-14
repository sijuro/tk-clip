import pathlib

p = pathlib.Path("/opt/autocrop-vertical/main.py")
s = p.read_text(encoding="utf-8")

old_block = (
    '    if not scenes:\n'
    '        print("\u274c No scenes were detected. Aborting.")\n'
    '        sys.exit(1)\n'
)
new_block = (
    '    if not scenes:\n'
    '        print("\u26a0\ufe0f  No scene cuts detected; treating the whole video as a single scene.")\n'
    '        from scenedetect.frame_timecode import FrameTimecode\n'
    '        cap_check = cv2.VideoCapture(input_video)\n'
    '        total_frames_check = int(cap_check.get(cv2.CAP_PROP_FRAME_COUNT))\n'
    '        cap_check.release()\n'
    '        fps_check = get_video_properties(input_video)[2]\n'
    '        scenes = [(FrameTimecode(0, fps_check), FrameTimecode(total_frames_check, fps_check))]\n'
)

if old_block not in s:
    raise SystemExit("patch target not found in main.py")

p.write_text(s.replace(old_block, new_block, 1), encoding="utf-8")
print("autocrop patched: single-scene fallback enabled")
