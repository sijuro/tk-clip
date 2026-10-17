import pathlib

p = pathlib.Path("/opt/autocrop-vertical/main.py")
s = p.read_text(encoding="utf-8")

# --- 1. Añadir detector DNN de caras (res10 SSD) manteniendo Haar como respaldo ---
old_cascade = (
    "def get_face_cascade():\n"
    "    global _face_cascade\n"
    "    if _face_cascade is None:\n"
    "        import cv2\n"
    "        _face_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_default.xml')\n"
    "    return _face_cascade\n"
)

new_cascade = (
    "_face_net = None\n"
    "_face_net_failed = False\n"
    "_FACE_PROTO = os.environ.get('FACE_DETECTOR_PROTO', '/opt/face-detector/deploy.prototxt')\n"
    "_FACE_MODEL = os.environ.get('FACE_DETECTOR_MODEL', '/opt/face-detector/res10_300x300_ssd_iter_140000.caffemodel')\n"
    "_FACE_CONF = float(os.environ.get('FACE_DETECTION_CONFIDENCE', '0.5'))\n"
    "\n"
    "def get_face_net():\n"
    "    global _face_net, _face_net_failed\n"
    "    if _face_net is not None:\n"
    "        return _face_net\n"
    "    if _face_net_failed:\n"
    "        return None\n"
    "    import cv2\n"
    "    if not (os.path.isfile(_FACE_PROTO) and os.path.isfile(_FACE_MODEL)):\n"
    "        print('[face-dnn] modelo no encontrado (' + _FACE_PROTO + '); usando Haar')\n"
    "        _face_net_failed = True\n"
    "        return None\n"
    "    try:\n"
    "        _face_net = cv2.dnn.readNetFromCaffe(_FACE_PROTO, _FACE_MODEL)\n"
    "        print('[face-dnn] detector DNN res10 SSD cargado')\n"
    "        return _face_net\n"
    "    except Exception as exc:\n"
    "        print('[face-dnn] error cargando DNN: ' + str(exc) + '; usando Haar')\n"
    "        _face_net_failed = True\n"
    "        return None\n"
    "\n"
    "def detect_faces_dnn(roi):\n"
    "    net = get_face_net()\n"
    "    if net is None:\n"
    "        return []\n"
    "    import cv2\n"
    "    fh, fw = roi.shape[:2]\n"
    "    if fw < 10 or fh < 10:\n"
    "        return []\n"
    "    blob = cv2.dnn.blobFromImage(roi, 1.0, (300, 300), (104.0, 177.0, 123.0), swapRB=False, crop=False)\n"
    "    net.setInput(blob)\n"
    "    detections = net.forward()\n"
    "    faces = []\n"
    "    for i in range(detections.shape[2]):\n"
    "        conf = float(detections[0, 0, i, 2])\n"
    "        if conf < _FACE_CONF:\n"
    "            continue\n"
    "        x1 = int(detections[0, 0, i, 3] * fw)\n"
    "        y1 = int(detections[0, 0, i, 4] * fh)\n"
    "        x2 = int(detections[0, 0, i, 5] * fw)\n"
    "        y2 = int(detections[0, 0, i, 6] * fh)\n"
    "        faces.append([x1, y1, x2, y2])\n"
    "    return faces\n"
    "\n"
    "def get_face_cascade():\n"
    "    global _face_cascade\n"
    "    if _face_cascade is None:\n"
    "        import cv2\n"
    "        _face_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_default.xml')\n"
    "    return _face_cascade\n"
)

# --- 2. Usar DNN para detectar la cara dentro de cada persona (Haar de respaldo) ---
old_face_block = (
    "                person_roi_gray = cv2.cvtColor(frame[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY)\n"
    "                faces = get_face_cascade().detectMultiScale(person_roi_gray, scaleFactor=1.1, minNeighbors=5, minSize=(30, 30))\n"
    "\n"
    "                face_box = None\n"
    "                if len(faces) > 0:\n"
    "                    fx, fy, fw, fh = faces[0]\n"
    "                    face_box = [x1 + fx, y1 + fy, x1 + fx + fw, y1 + fy + fh]\n"
    "\n"
    "                detected_objects.append({'person_box': person_box, 'face_box': face_box})\n"
)

new_face_block = (
    "                roi = frame[y1:y2, x1:x2]\n"
    "                face_box = None\n"
    "                dnn_faces = detect_faces_dnn(roi)\n"
    "                if dnn_faces:\n"
    "                    fx1, fy1, fx2, fy2 = max(dnn_faces, key=lambda f: (f[2] - f[0]) * (f[3] - f[1]))\n"
    "                    face_box = [x1 + fx1, y1 + fy1, x1 + fx2, y1 + fy2]\n"
    "                if face_box is None:\n"
    "                    person_roi_gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)\n"
    "                    faces = get_face_cascade().detectMultiScale(person_roi_gray, scaleFactor=1.1, minNeighbors=5, minSize=(30, 30))\n"
    "                    if len(faces) > 0:\n"
    "                        fx, fy, fw, fh = faces[0]\n"
    "                        face_box = [x1 + fx, y1 + fy, x1 + fx + fw, y1 + fy + fh]\n"
    "\n"
    "                detected_objects.append({'person_box': person_box, 'face_box': face_box})\n"
)

if old_cascade not in s:
    raise SystemExit("patch_face_detection: no se encontró get_face_cascade en main.py")

if old_face_block not in s:
    raise SystemExit("patch_face_detection: no se encontró el bloque de detección de caras en main.py")

s = s.replace(old_cascade, new_cascade, 1)
s = s.replace(old_face_block, new_face_block, 1)
p.write_text(s, encoding="utf-8")
print("autocrop patched: DNN face detection (res10 SSD) with Haar fallback")
