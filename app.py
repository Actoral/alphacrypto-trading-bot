from flask import Flask, jsonify
from flask_cors import CORS
from datetime import datetime

app = Flask(__name__)
CORS(app)

@app.route('/')
def index():
    return '''<!DOCTYPE html><html><head><title>AlphaSignals</title><style>body{background:#000;color:#fff;font-family:Arial;padding:40px}h1{color:#00d9e9}.signal{font-size:48px;font-weight:bold;margin:20px 0}</style></head><body><h1>🚀 AlphaSignals</h1><p>Status: <strong style="color:#00d9e9;">RUNNING</strong></p><div class="signal">HOLD (53/100)</div><p>Trading bot is live...</p></body></html>'''

@app.route('/api/status')
def status():
    return jsonify({"status": "running", "signal": "HOLD", "score": 53})

if __name__ == "__main__":
    print("\n" + "="*55)
    print("  ALPHA ROBOT PLATFORM")
    print("="*55)
    print("  URL: http://localhost:8083")
    print("="*55 + "\n")
    app.run(debug=False, host='127.0.0.1', port=8083)
