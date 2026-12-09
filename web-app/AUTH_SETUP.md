# Web App Accounts

The web app uses username/password accounts stored in SQLite. There is no default admin account; create the first account from the app's sign-in page.

## Run locally

From the repository root:

```powershell
python -m pip install -r web-app/requirements-web.txt
python -m pip install -r web-app/requirements-fire.txt
python -m pip install -r web-app/requirements-network-cameras.txt
$env:SECRET_KEY = "replace-with-a-long-random-secret"
python web-app\api.py
```

Open `http://127.0.0.1:5000`, choose **Create account**, and sign in. Browser camera permissions work on localhost or HTTPS.

Passwords must be at least 8 characters and contain an uppercase letter, a lowercase letter, a number, and a special character. Account information and alert history are stored in `web-app/users.db`. Back up that file securely and do not commit or share it.

Set a strong, unique `SECRET_KEY` before deploying. The built-in development key is not suitable for production. Use HTTPS and a production WSGI server for any network-accessible deployment.

Experimental fire/smoke checks send a reduced camera frame to the app server every 3 seconds; frames are processed in memory and not stored. Remote hosting sends the frames off-device. The model is advisory, may be wrong or miss a fire, and is not a substitute for certified smoke alarms. The app does not place phone calls or contact emergency services. Model weights download on first use; review the model/runtime licenses before distributing the app.
