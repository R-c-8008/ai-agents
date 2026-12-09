import { connectBrowserCamera, disconnectBrowserCamera } from '/cameraConnect.js';

const authView = document.getElementById('auth-view');
const dashboard = document.getElementById('dashboard');
const loginForm = document.getElementById('login-form');
const registerForm = document.getElementById('register-form');
const cameraSessions = new Map();
let motionDetectionEnabled = true;
let fireDetectionEnabled = true;
let personDetectionEnabled = true;
const checkInterval = 3000;

async function api(path, options = {}) {
  const headers = new Headers(options.headers || {});
  if (options.body && !(options.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  const response = await fetch(path, {
    ...options,
    headers,
    credentials: 'same-origin'
  });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(result.error || `Request failed (${response.status})`);
  }
  return result;
}

function showError(elementId, message = '') {
  document.getElementById(elementId).textContent = message;
}

function showDashboard(username) {
  authView.hidden = true;
  dashboard.hidden = false;
  document.getElementById('welcome').textContent = `Signed in as ${username}`;
  showError('login-error');
  showError('register-error');
  refreshDashboard().catch((error) => {
    document.getElementById('system-status').textContent = error.message;
  });
}

async function refreshDashboard() {
  const [status, cameraData, eventData] = await Promise.all([
    api('/api/status'),
    api('/api/cameras'),
    api('/api/threats')
  ]);
  document.getElementById('system-status').textContent =
    `${status.monitoring ? 'Monitoring active' : 'Not monitoring'} · ` +
    `${status.cameras_monitoring} camera(s) monitoring · ` +
    `${status.threats_detected} camera alert(s)`;
  renderCameras(cameraData.cameras);
  renderEvents(eventData.threats);
}

function renderCameras(cameras) {
  const list = document.getElementById('camera-list');
  list.replaceChildren();
  if (cameras.length === 0) {
    list.innerHTML = '<p class="muted">No camera sessions yet.</p>';
    return;
  }
  cameras.forEach((camera) => {
    let activeCamera = cameraSessions.get(camera.id);
    const isNewCamera = !activeCamera;
    if (!activeCamera) {
      activeCamera = createCameraCard(camera);
      cameraSessions.set(camera.id, activeCamera);
      if (camera.camera_type === 'network_camera' && camera.monitoring) {
        startCameraChecks(activeCamera);
      }
    }
    const wasMonitoring = activeCamera.monitoring;
    activeCamera.monitoring = Boolean(camera.monitoring);
    activeCamera.stopButton.disabled = !activeCamera.monitoring;
    if (isNewCamera || wasMonitoring !== activeCamera.monitoring) {
      activeCamera.cardStatus.textContent = camera.monitoring
        ? camera.camera_type === 'browser_webcam'
          ? 'Browser stream ended after page reload; remove and add it again.'
          : 'Connecting to RTSP camera…'
        : 'Monitoring stopped.';
    }
    list.append(activeCamera.card);
  });
}

function createCameraCard(camera, video = null, stream = null) {
  const item = document.createElement('article');
  item.className = 'camera-item';
  const name = document.createElement('strong');
  name.textContent = camera.name;
  const status = document.createElement('p');
  status.className = 'muted';
  const preview = video || document.createElement('img');
  preview.className = 'camera-frame';
  if (!video) {
    preview.alt = `${camera.name} live camera frame`;
    preview.hidden = camera.camera_type !== 'network_camera';
  }
  const detectionStatus = document.createElement('p');
  detectionStatus.className = 'muted';
  detectionStatus.textContent = 'Detection checks waiting.';
  const controls = document.createElement('div');
  controls.className = 'actions';
  const stopButton = document.createElement('button');
  stopButton.type = 'button';
  stopButton.className = 'danger';
  stopButton.textContent = 'Stop monitoring';
  stopButton.addEventListener('click', () => stopCamera(camera.id));
  const removeButton = document.createElement('button');
  removeButton.type = 'button';
  removeButton.className = 'secondary';
  removeButton.textContent = 'Remove';
  removeButton.addEventListener('click', () => removeCamera(camera.id));
  controls.append(stopButton, removeButton);
  item.append(name, status, preview, detectionStatus, controls);
  return {
    id: camera.id,
    name: camera.name,
    type: camera.camera_type,
    monitoring: Boolean(camera.monitoring),
    stream,
    video: video || null,
    preview: video ? null : preview,
    previewUrl: null,
    card: item,
    cardStatus: status,
    detectionStatus,
    stopButton,
    frameCanvas: document.createElement('canvas'),
    motionCanvas: document.createElement('canvas'),
    previousFrame: null,
    lastMotionAt: 0,
    fireSamples: [],
    fireMisses: 0,
    fireAlertActive: false,
    personSamples: [],
    personMisses: 0,
    personAlertActive: false,
    timer: null,
    fireAvailable: true,
    personAvailable: true
  };
}

function renderEvents(events) {
  const list = document.getElementById('event-list');
  list.replaceChildren();
  if (events.length === 0) {
    const row = list.insertRow();
    const cell = row.insertCell();
    cell.colSpan = 6;
    cell.className = 'muted';
    cell.textContent = 'No events recorded.';
    return;
  }

  events.forEach((event) => {
    const row = list.insertRow();
    const time = row.insertCell();
    time.textContent = new Date(event.timestamp).toLocaleString();
    row.insertCell().textContent = event.description;
    const severity = row.insertCell();
    const badge = document.createElement('span');
    badge.className = `badge ${event.severity}`;
    badge.textContent = event.severity;
    severity.append(badge);
    row.insertCell().textContent = event.source;
    row.insertCell().textContent = event.status;
    const actions = row.insertCell();
    if (event.status === 'active') {
      const clearButton = document.createElement('button');
      clearButton.type = 'button';
      clearButton.className = 'secondary';
      clearButton.textContent = 'Clear';
      clearButton.addEventListener('click', () => clearEvent(event.id));
      actions.append(clearButton);
    }
  });
}

async function clearEvent(id) {
  try {
    await api(`/api/threats/${id}/clear`, { method: 'POST' });
    await refreshDashboard();
  } catch (error) {
    showError('camera-error', error.message);
  }
}

function updateDetectionButton(button, enabled, label) {
  button.setAttribute('aria-pressed', String(enabled));
  button.textContent = `${label}: ${enabled ? 'On' : 'Off'}`;
}

async function refreshBrowserDevices() {
  const selector = document.getElementById('camera-device');
  if (!navigator.mediaDevices?.enumerateDevices) {
    selector.replaceChildren(new Option('Webcam listing unavailable', ''));
    return;
  }
  try {
    const devices = await navigator.mediaDevices.enumerateDevices();
    const selected = selector.value;
    const cameras = devices.filter((device) => device.kind === 'videoinput');
    selector.replaceChildren(
      ...cameras.map((device, index) =>
        new Option(device.label || `Webcam ${index + 1}`, device.deviceId)
      )
    );
    if (selected && cameras.some((device) => device.deviceId === selected)) {
      selector.value = selected;
    }
    if (!cameras.length) {
      selector.add(new Option('No browser webcam found', ''));
    }
  } catch (error) {
    showError('camera-error', `Could not list webcams: ${error.message}`);
  }
}

async function addCamera() {
  showError('camera-error');
  const name = document.getElementById('camera-name').value.trim();
  if (!name) {
    showError('camera-error', 'Enter a camera name.');
    return;
  }

  const button = document.getElementById('add-camera');
  button.disabled = true;
  let stream = null;
  let video = null;
  try {
    const sourceType = document.getElementById('camera-source-type').value;
    let result;
    if (sourceType === 'network_camera') {
      const streamUrl = document.getElementById('camera-stream-url').value.trim();
      result = await api('/api/cameras', {
        method: 'POST',
        body: JSON.stringify({ camera_name: name, stream_url: streamUrl })
      });
    } else {
      const deviceId = document.getElementById('camera-device').value;
      video = document.createElement('video');
      video.autoplay = true;
      video.muted = true;
      video.playsInline = true;
      stream = await connectBrowserCamera(video, deviceId || undefined);
      result = await api('/api/start', {
        method: 'POST',
        body: JSON.stringify({ camera_name: name })
      });
    }

    const camera = createCameraCard(
      {
        ...result,
        name: result.camera_name,
        camera_type: result.camera_type || sourceType,
        monitoring: 1
      },
      video,
      stream
    );
    cameraSessions.set(result.camera_id, camera);
    startCameraChecks(camera);
    await refreshDashboard();
    document.getElementById('camera-name').value = `${name} 2`;
    if (sourceType === 'browser_webcam') {
      await refreshBrowserDevices();
    }
    if (sourceType === 'network_camera') {
      document.getElementById('camera-stream-url').value = '';
    }
  } catch (error) {
    if (stream) {
      disconnectBrowserCamera(video, stream);
    }
    showError('camera-error', error.message);
  } finally {
    button.disabled = false;
  }
}

async function stopCamera(cameraId) {
  const camera = cameraSessions.get(cameraId);
  try {
    await api(`/api/cameras/${cameraId}/stop`, { method: 'POST' });
    if (camera) {
      camera.monitoring = false;
      window.clearTimeout(camera.timer);
      if (camera.stream) {
        disconnectBrowserCamera(camera.video, camera.stream);
        camera.stream = null;
      }
      if (camera.previewUrl) {
        URL.revokeObjectURL(camera.previewUrl);
        camera.previewUrl = null;
      }
      camera.cardStatus.textContent = 'Monitoring stopped.';
      camera.stopButton.disabled = true;
    }
    await refreshDashboard();
  } catch (error) {
    showError('camera-error', error.message);
  }
}

async function removeCamera(cameraId) {
  const camera = cameraSessions.get(cameraId);
  try {
    if (camera?.monitoring) {
      await stopCamera(cameraId);
    }
    await api(`/api/cameras/${cameraId}`, { method: 'DELETE' });
    cameraSessions.delete(cameraId);
    await refreshDashboard();
  } catch (error) {
    showError('camera-error', error.message);
  }
}

async function stopAllCameras() {
  await api('/api/stop', { method: 'POST' });
  for (const camera of cameraSessions.values()) {
    camera.monitoring = false;
    window.clearTimeout(camera.timer);
    if (camera.stream) {
      disconnectBrowserCamera(camera.video, camera.stream);
      camera.stream = null;
    }
    if (camera.previewUrl) {
      URL.revokeObjectURL(camera.previewUrl);
      camera.previewUrl = null;
    }
    camera.cardStatus.textContent = 'Monitoring stopped.';
    camera.stopButton.disabled = true;
  }
}

function startCameraChecks(camera) {
  camera.monitoring = true;
  camera.stopButton.disabled = false;
  camera.cardStatus.textContent = camera.type === 'network_camera'
    ? 'Connecting to RTSP camera…'
    : 'Browser webcam monitoring active.';
  inspectCameraFrame(camera);
}

async function captureCameraFrame(camera) {
  let source;
  let remoteBlob = null;
  if (camera.type === 'network_camera') {
    const response = await fetch(`/api/cameras/${camera.id}/frame`, {
      credentials: 'same-origin'
    });
    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new Error(error.error || `Camera frame request failed (${response.status})`);
    }
    remoteBlob = await response.blob();
    source = await createImageBitmap(remoteBlob);
  } else {
    if (!camera.stream || camera.video.readyState < HTMLMediaElement.HAVE_CURRENT_DATA) {
      throw new Error('Waiting for webcam video.');
    }
    source = camera.video;
  }

  const width = source.videoWidth || source.width;
  const height = source.videoHeight || source.height;
  if (!width || !height) {
    if (source !== camera.video) {
      source.close();
    }
    throw new Error('Camera has not produced a usable frame yet.');
  }
  const scale = Math.min(320 / width, 240 / height, 1);
  camera.frameCanvas.width = Math.max(1, Math.round(width * scale));
  camera.frameCanvas.height = Math.max(1, Math.round(height * scale));
  camera.frameCanvas.getContext('2d').drawImage(
    source, 0, 0, camera.frameCanvas.width, camera.frameCanvas.height
  );
  const frame = remoteBlob || await new Promise((resolve) =>
    camera.frameCanvas.toBlob(resolve, 'image/jpeg', 0.65)
  );

  if (camera.type === 'network_camera') {
    if (camera.previewUrl) {
      URL.revokeObjectURL(camera.previewUrl);
    }
    camera.previewUrl = URL.createObjectURL(frame);
    camera.preview.src = camera.previewUrl;
  }
  if (source !== camera.video) {
    source.close();
  }
  return frame;
}

async function inspectCameraFrame(camera) {
  if (!camera.monitoring) {
    return;
  }
  try {
    const frame = await captureCameraFrame(camera);
    if (!frame) {
      throw new Error('Could not encode the camera frame.');
    }
    const alerts = [];
    if (motionDetectionEnabled) {
      await checkMotion(camera);
    }
    if (fireDetectionEnabled) {
      if (camera.fireAvailable) {
        const detections = await postDetection(camera, '/api/fire-detect', frame);
        await processFireDetections(camera, detections);
      }
      alerts.push(camera.fireAvailable ? 'fire/smoke checked' : 'fire/smoke unavailable');
    }
    if (personDetectionEnabled) {
      if (camera.personAvailable) {
        const detections = await postDetection(camera, '/api/person-detect', frame);
        await processPersonDetections(camera, detections);
      }
      alerts.push(camera.personAvailable ? 'person checked' : 'person unavailable');
    }
    camera.detectionStatus.textContent = alerts.length
      ? alerts.join(' · ') + ' · every 3 seconds'
      : 'AI detection is off or unavailable.';
    camera.cardStatus.textContent = camera.type === 'network_camera'
      ? 'RTSP camera connected.'
      : 'Browser webcam monitoring active.';
  } catch (error) {
    camera.cardStatus.textContent = error.message;
  } finally {
    if (camera.monitoring) {
      camera.timer = window.setTimeout(
        () => inspectCameraFrame(camera),
        checkInterval
      );
    }
  }
}

async function postDetection(camera, path, frame) {
  const formData = new FormData();
  formData.append('frame', frame, 'camera-frame.jpg');
  formData.append('camera_id', camera.id);
  try {
    const result = await api(path, {
      method: 'POST',
      body: formData
    });
    return result.detections;
  } catch (error) {
    if (path === '/api/fire-detect') {
      camera.fireAvailable = false;
    } else {
      camera.personAvailable = false;
    }
    camera.detectionStatus.textContent = error.message;
    return [];
  }
}

async function checkMotion(camera) {
  const canvas = camera.motionCanvas;
  canvas.width = 80;
  canvas.height = 45;
  const context = canvas.getContext('2d', { willReadFrequently: true });
  context.drawImage(camera.frameCanvas, 0, 0, canvas.width, canvas.height);
  const pixels = context.getImageData(0, 0, canvas.width, canvas.height).data;
  const frame = new Uint8Array(canvas.width * canvas.height);
  for (let pixel = 0, offset = 0; offset < pixels.length; pixel++, offset += 4) {
    frame[pixel] = (pixels[offset] + pixels[offset + 1] + pixels[offset + 2]) / 3;
  }

  if (camera.previousFrame && Date.now() - camera.lastMotionAt >= 10000) {
    let changedPixels = 0;
    for (let index = 0; index < frame.length; index++) {
      if (Math.abs(frame[index] - camera.previousFrame[index]) > 32) {
        changedPixels++;
      }
    }
    if (changedPixels / frame.length >= 0.06) {
      camera.lastMotionAt = Date.now();
      await recordCameraAlert(camera, {
        type: 'motion_detected',
        severity: 'low',
        description: 'Motion detected in camera view'
      });
    }
  }
  camera.previousFrame = frame;
}

async function recordCameraAlert(camera, event) {
  await api('/api/threats', {
    method: 'POST',
    body: JSON.stringify({ ...event, source: camera.name })
  });
  await refreshDashboard();
}

async function processPersonDetections(camera, detections) {
  const found = detections
    .filter((detection) =>
      detection.label === 'person' && detection.confidence >= 0.55
    )
    .sort((left, right) => right.confidence - left.confidence)[0] || null;

  camera.personSamples.push(found);
  if (camera.personSamples.length > 5) {
    camera.personSamples.shift();
  }
  camera.personMisses = found ? 0 : camera.personMisses + 1;
  if (camera.personAlertActive && camera.personMisses >= 10) {
    camera.personAlertActive = false;
    camera.personSamples = [];
  }

  const confirmedSamples = camera.personSamples.filter(Boolean);
  if (!camera.personAlertActive && confirmedSamples.length >= 3) {
    camera.personAlertActive = true;
    const detection = confirmedSamples[confirmedSamples.length - 1];
    await recordCameraAlert(camera, {
      type: 'possible_person',
      severity: 'medium',
      description: `Model detected a possible person (${Math.round(detection.confidence * 100)}% confidence); identity and intent are unknown.`
    });
  }
}

async function processFireDetections(camera, detections) {
  const found = detections
    .filter((detection) =>
      (detection.label === 'fire' || detection.label === 'smoke') &&
      detection.confidence >= 0.5
    )
    .sort((left, right) => right.confidence - left.confidence)[0] || null;

  camera.fireSamples.push(found);
  if (camera.fireSamples.length > 5) {
    camera.fireSamples.shift();
  }
  camera.fireMisses = found ? 0 : camera.fireMisses + 1;
  if (camera.fireAlertActive && camera.fireMisses >= 10) {
    camera.fireAlertActive = false;
    camera.fireSamples = [];
  }

  const confirmedSamples = camera.fireSamples.filter(Boolean);
  if (!camera.fireAlertActive && confirmedSamples.length >= 3) {
    camera.fireAlertActive = true;
    const detection = confirmedSamples[confirmedSamples.length - 1];
    await recordCameraAlert(camera, {
      type: detection.label === 'fire' ? 'possible_fire' : 'possible_smoke',
      severity: 'high',
      description: `Model flagged possible ${detection.label} (${Math.round(detection.confidence * 100)}% confidence); verify immediately.`
    });
  }
}

document.getElementById('motion-detection-enabled').addEventListener('click', (event) => {
  motionDetectionEnabled = !motionDetectionEnabled;
  updateDetectionButton(event.currentTarget, motionDetectionEnabled, 'Motion');
  for (const camera of cameraSessions.values()) {
    camera.previousFrame = null;
  }
});

document.getElementById('fire-detection-enabled').addEventListener('click', (event) => {
  fireDetectionEnabled = !fireDetectionEnabled;
  updateDetectionButton(event.currentTarget, fireDetectionEnabled, 'Fire/smoke');
  for (const camera of cameraSessions.values()) {
    camera.fireSamples = [];
    camera.fireAlertActive = false;
    camera.fireAvailable = true;
  }
});

document.getElementById('person-detection-enabled').addEventListener('click', (event) => {
  personDetectionEnabled = !personDetectionEnabled;
  updateDetectionButton(event.currentTarget, personDetectionEnabled, 'Person detection');
  for (const camera of cameraSessions.values()) {
    camera.personSamples = [];
    camera.personAlertActive = false;
    camera.personAvailable = true;
  }
});

document.getElementById('camera-source-type').addEventListener('change', (event) => {
  const isNetwork = event.target.value === 'network_camera';
  document.getElementById('network-camera-options').hidden = !isNetwork;
  document.getElementById('browser-camera-options').hidden = isNetwork;
});

document.getElementById('add-camera').addEventListener('click', addCamera);
document.getElementById('refresh-cameras').addEventListener('click', () => {
  refreshBrowserDevices();
});

loginForm.addEventListener('submit', async (event) => {
  event.preventDefault();
  showError('login-error');
  const formData = new FormData(loginForm);
  try {
    const result = await api('/api/login', {
      method: 'POST',
      body: JSON.stringify({
        username: formData.get('username').trim(),
        password: formData.get('password')
      })
    });
    showDashboard(result.username);
  } catch (error) {
    showError('login-error', error.message);
  }
});

registerForm.addEventListener('submit', async (event) => {
  event.preventDefault();
  showError('register-error');
  const formData = new FormData(registerForm);
  try {
    await api('/api/register', {
      method: 'POST',
      body: JSON.stringify({
        username: formData.get('username').trim(),
        email: formData.get('email').trim(),
        password: formData.get('password')
      })
    });
    registerForm.hidden = true;
    loginForm.hidden = false;
    document.getElementById('login-username').value = formData.get('username').trim();
    showError('login-error', 'Account created. Sign in to continue.');
    registerForm.reset();
  } catch (error) {
    showError('register-error', error.message);
  }
});

document.getElementById('show-register').addEventListener('click', () => {
  loginForm.hidden = true;
  registerForm.hidden = false;
  showError('login-error');
});

document.getElementById('show-login').addEventListener('click', () => {
  registerForm.hidden = true;
  loginForm.hidden = false;
  showError('register-error');
});

document.getElementById('refresh-events').addEventListener('click', () => {
  refreshDashboard().catch((error) => showError('camera-error', error.message));
});

document.getElementById('logout').addEventListener('click', async () => {
  try {
    await stopAllCameras();
    await api('/api/logout', { method: 'POST' });
    dashboard.hidden = true;
    authView.hidden = false;
  } catch (error) {
    showError('camera-error', error.message);
  }
});

window.addEventListener('pagehide', () => {
  for (const camera of cameraSessions.values()) {
    if (camera.stream) {
      disconnectBrowserCamera(camera.video, camera.stream);
    }
  }
  if (cameraSessions.size) {
    navigator.sendBeacon('/api/stop', new Blob([], { type: 'text/plain' }));
  }
});

refreshBrowserDevices();
navigator.mediaDevices?.addEventListener?.('devicechange', refreshBrowserDevices);

api('/api/auth/status')
  .then((result) => {
    if (result.authenticated) {
      showDashboard(result.username);
    }
  })
  .catch((error) => showError('login-error', error.message));
