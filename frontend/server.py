\
\
\
\
\
\
\
\
\
\
   
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import torch
from flask import Flask, jsonify, request
from flask_cors import CORS

from models import MOVE_MODELS
from prepare_dataset import (
    HPF_HZ,
    TARGET_HZ,
    WINDOW_LEN,
    estimate_gravity_direction,
    highpass,
    resample_to_grid,
    rotation_to_canonical_down,
)

MOVE_CLASSES   = ["JAB", "CROSS", "HOOK", "UPPERCUT"]
FEEDBACK = {
    ("JAB",      True):  "Clean jab — good snap and retraction.",
    ("JAB",      False): "Jab needs work — watch your retraction speed and wrist alignment.",
    ("CROSS",    True):  "Solid cross — good hip rotation and extension.",
    ("CROSS",    False): "Cross needs work — drive from the hip, don't arm-punch.",
    ("HOOK",     True):  "Nice hook — elbow stayed level, torso led the arc.",
    ("HOOK",     False): "Hook needs work — keep the elbow at 90° and lead with the hip.",
    ("UPPERCUT", True):  "Strong uppercut — good leg drive and compact elbow.",
    ("UPPERCUT", False): "Uppercut needs work — use your legs and keep the elbow tight.",
}
ISSUES = {
    ("JAB",      False): ["slow retraction", "wrist misalignment"],
    ("CROSS",    False): ["arm-only punch", "insufficient hip rotation"],
    ("HOOK",     False): ["dropped elbow", "shoulder-led arc"],
    ("UPPERCUT", False): ["no leg drive", "elbow flaring"],
}

app = Flask(__name__)
CORS(app)

model      = None
scaler_std = None
device     = torch.device("cpu")

def load_model(model_name: str, weights_path: Path, dataset_path: Path) -> None:
    global model, scaler_std, device

    if torch.cuda.is_available():
        device = torch.device("cuda")
    elif torch.backends.mps.is_available():
        device = torch.device("mps")

    model = MOVE_MODELS[model_name](n_classes=len(MOVE_CLASSES))
    state = torch.load(weights_path, map_location=device)
    model.load_state_dict(state)
    model.to(device)
    model.eval()
    print(f"Loaded {model_name} from {weights_path}")

    data = np.load(dataset_path, allow_pickle=True)
    scaler_std = data["scaler_std"].astype(np.float32)
    print(f"Scaler std loaded: {np.round(scaler_std, 3).tolist()}")

def preprocess_single_frame(gx: float, gy: float, gz: float,
                             ax: float, ay: float, az: float) -> np.ndarray:
\
\
\
\
\
       
    gyro = np.array([[gx, gy, gz]], dtype=np.float64)
    acc  = np.array([[ax, ay, az]], dtype=np.float64)

                                                                             
    gravity = acc[0]
    norm = np.linalg.norm(gravity)
    if norm > 1e-6:
        R = rotation_to_canonical_down(gravity / norm)
        gyro = gyro @ R.T
        acc  = acc  @ R.T

                                                                      
                                              

    signal_1d = np.concatenate([gyro, acc], axis=1).astype(np.float32)          

                                    
    window = np.zeros((WINDOW_LEN, 6), dtype=np.float32)
    centre = WINDOW_LEN // 2
    window[centre] = signal_1d[0]

                                                               
    if scaler_std is not None:
        window = window / scaler_std

    return window            

@app.route("/predict", methods=["POST"])
def predict():
    body = request.get_json(force=True)

    required = {"gx", "gy", "gz", "ax", "ay", "az", "expected"}
    missing = required - body.keys()
    if missing:
        return jsonify({"error": f"Missing fields: {missing}"}), 400

    try:
        gx = float(body["gx"]); gy = float(body["gy"]); gz = float(body["gz"])
        ax = float(body["ax"]); ay = float(body["ay"]); az = float(body["az"])
        expected = str(body["expected"]).upper()
    except (ValueError, TypeError) as e:
        return jsonify({"error": str(e)}), 400

    if expected not in MOVE_CLASSES:
        return jsonify({"error": f"Unknown punch type: {expected}"}), 400

    window = preprocess_single_frame(gx, gy, gz, ax, ay, az)
    x = torch.from_numpy(window).unsqueeze(0).to(device)                

    with torch.no_grad():
        logits = model(x)                                           
        probs  = torch.softmax(logits, dim=1)[0].cpu().numpy()

    pred_idx    = int(probs.argmax())
    punch_detected = MOVE_CLASSES[pred_idx]
    confidence  = int(round(float(probs[pred_idx]) * 100))

                                                                     
    is_correct  = (punch_detected == expected) and (confidence >= 50)
    verdict     = "CORRECT" if is_correct else "WRONG"

    feedback = FEEDBACK.get((expected, is_correct),
                                                                         )
    issues   = ISSUES.get((expected, is_correct), [])

    return jsonify({
                 :        verdict,
                    :     confidence,
                        : punch_detected,
                  :       feedback,
                :         issues,
    })

@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok", "model_loaded": model is not None})

def main() -> None:
    parser = argparse.ArgumentParser(description="sensAI local inference server")
    parser.add_argument("--model",   default="DilatedCNN",
                        choices=list(MOVE_MODELS),
                        help="Architecture to load (default: DilatedCNN)")
    parser.add_argument("--weights", type=Path,
                        default=Path("runs/move_classifier/weights/DilatedCNN_best.pt"),
                        help="Path to the .pt weights file")
    parser.add_argument("--dataset", type=Path, default=Path("dataset.npz"),
                        help="dataset.npz — used to load the scaler_std")
    parser.add_argument("--port",    type=int, default=5000)
    parser.add_argument("--host",    default="127.0.0.1")
    args = parser.parse_args()

    if not args.weights.exists():
        raise FileNotFoundError(f"Weights not found: {args.weights}")
    if not args.dataset.exists():
        raise FileNotFoundError(f"Dataset not found: {args.dataset} — needed for scaler_std")

    load_model(args.model, args.weights, args.dataset)
    print(f"sensAI inference server running on http://{args.host}:{args.port}")
    app.run(host=args.host, port=args.port, debug=False)

if __name__ == "__main__":
    main()
