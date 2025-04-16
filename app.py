import pandas as pd
import numpy as np
from flask import Flask, request, jsonify, render_template
import joblib
from math import radians, cos, sin, asin, sqrt
from datetime import datetime, timedelta
import os

# --- Configuration ---
MODEL_DIR = "clustering_output_final"
DONOR_FILE = "enhanced_donors_weighted.csv"
BANK_FILE = "blood_banks_weighted.csv" # Needed for the bank list
SCALER_PATH = os.path.join(MODEL_DIR, "geo_scaler.joblib")
CLUSTER_MODEL_PATH = None # Will find dynamically
MIN_DAYS_BETWEEN_DONATIONS = 90
DEFAULT_MAX_RECOMMENDATIONS = 10

app = Flask(__name__)

# --- Load Models and Data ONCE at Startup ---
print("Loading models and data for Flask app...")
scaler = None
cluster_model = None
donors_df = pd.DataFrame()
banks_df = pd.DataFrame() # Initialize banks_df

try:
    # Load Scaler
    scaler = joblib.load(SCALER_PATH)
    print(f"Loaded scaler from: {SCALER_PATH}")

    # Find and Load Best Clustering Model
    model_files = [f for f in os.listdir(MODEL_DIR) if f.endswith('_model.joblib')]
    if not model_files:
        raise FileNotFoundError("No cluster model file found in directory.")
    CLUSTER_MODEL_PATH = os.path.join(MODEL_DIR, model_files[0])
    cluster_model = joblib.load(CLUSTER_MODEL_PATH)
    print(f"Loaded cluster model from: {CLUSTER_MODEL_PATH}")

    # Load Donor Data
    donors_df = pd.read_csv(DONOR_FILE)
    # --- Preprocessing Donors ---
    donors_df['last_donation_date_dt'] = pd.to_datetime(donors_df['last_donation_date'], errors='coerce')
    donors_df['is_eligible_now'] = donors_df['last_donation_date_dt'].apply(
        lambda d: (pd.isna(d) or (datetime.now() - d).days >= MIN_DAYS_BETWEEN_DONATIONS)
    )
    # Apply cluster labels using loaded model/scaler
    geo_data_for_labeling = donors_df[['latitude', 'longitude']]
    geo_scaled_for_labeling = scaler.transform(geo_data_for_labeling)
    donors_df['cluster'] = cluster_model.predict(geo_scaled_for_labeling)
    print(f"Loaded and preprocessed {len(donors_df)} donors.")

    # Load Bank Data
    banks_df = pd.read_csv(BANK_FILE)
    print(f"Loaded {len(banks_df)} banks.")

    print("Models and data loaded successfully.")

except Exception as e:
    print(f"FATAL ERROR during startup: Could not load models or data - {e}")
    scaler = None
    cluster_model = None
    donors_df = pd.DataFrame()
    banks_df = pd.DataFrame()


# --- Helper Functions ---
def haversine(lon1, lat1, lon2, lat2):
    lon1, lat1, lon2, lat2 = map(radians, [lon1, lat1, lon2, lat2])
    a = sin((lat2 - lat1)/2)**2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1)/2)**2
    return 2 * asin(sqrt(a)) * 6371

def get_compatible_types(req_type):
    all_donor_types = list(donors_df['blood_type'].unique()) if not donors_df.empty else []
    rules = {'O-': ['O-'], 'O+': ['O+', 'O-'], 'A-': ['A-', 'O-'],
             'A+': ['A+', 'A-', 'O+', 'O-'], 'B-': ['B-', 'O-'],
             'B+': ['B+', 'B-', 'O+', 'O-'], 'AB-': ['AB-', 'B-', 'A-', 'O-'],
             'AB+': all_donor_types}
    return rules.get(req_type, [])

# --- Recommendation Function (Accepts Coords) ---
# (This function remains the same as the previous version)
def recommend_donors_by_coord(req_latitude, req_longitude, required_blood_type, max_recs=DEFAULT_MAX_RECOMMENDATIONS):
    if scaler is None or cluster_model is None or donors_df.empty:
        return {"error": "System not ready, models or data missing."}, 500

    request_coords_scaled = scaler.transform([[req_latitude, req_longitude]])
    request_cluster = cluster_model.predict(request_coords_scaled)[0]
    print(f"Request coords fall into Cluster: {request_cluster}")

    candidates = donors_df[donors_df['cluster'] == request_cluster].copy()
    if candidates.empty: return []

    compatible_types = get_compatible_types(required_blood_type)
    if not compatible_types: return {"error": f"Invalid blood type '{required_blood_type}'"}, 400
    candidates = candidates[candidates['blood_type'].isin(compatible_types)]
    if candidates.empty: return []

    candidates = candidates[candidates['is_eligible_now']]
    if candidates.empty: return []

    candidates['distance_km'] = candidates.apply(
        lambda r: haversine(req_longitude, req_latitude, r['longitude'], r['latitude']), axis=1
    )
    max_dist = candidates['distance_km'].max() + 0.01
    candidates['dist_score'] = 1 - (candidates['distance_km'] / max_dist)
    candidates['avail_bonus'] = candidates['availability_schedule'].str.contains("anytime", case=False, na=0).astype(int) * 0.1
    candidates['final_score'] = candidates['dist_score'] + candidates['avail_bonus']

    ranked = candidates.sort_values(by='final_score', ascending=False)
    output_cols = ['donor_id', 'name', 'city', 'latitude', 'longitude', 'blood_type',
                   'distance_km', 'final_score', 'cluster', 'contact_phone']
    output_cols_exist = [col for col in output_cols if col in ranked.columns]
    recommendations = ranked.head(max_recs)[output_cols_exist].to_dict('records')

    print(f"Found {len(recommendations)} final recommendations.")
    return recommendations

# --- Flask App Routes ---

@app.route("/")
def home():
    return render_template("index.html")

# --- NEW ENDPOINT to provide bank list ---
@app.route('/get_banks', methods=['GET'])
def get_banks():
    if banks_df.empty:
        return jsonify({"error": "Bank data not available."}), 500
    try:
        # Select necessary columns
        bank_list = banks_df[['bank_id', 'bank_name', 'city', 'latitude', 'longitude']].to_dict(orient='records')
        return jsonify(bank_list)
    except Exception as e:
        app.logger.error(f"Error in /get_banks: {e}", exc_info=True)
        return jsonify({"error": "Failed to retrieve bank list."}), 500

# --- MODIFIED /match endpoint (logic inside remains same) ---
@app.route('/match', methods=['POST'])
def match_donors_api():
    try:
        data = request.get_json()
        if not data:
            return jsonify({"error": "No input data provided"}), 400

        # Expecting lat/lon directly now, not bank_id
        req_lat = data.get('latitude')
        req_lon = data.get('longitude')
        req_type = data.get('required_blood_type')

        if not all([req_lat, req_lon, req_type]):
             return jsonify({"error": "Missing required fields: latitude, longitude, required_blood_type"}), 400

        results = recommend_donors_by_coord(float(req_lat), float(req_lon), str(req_type))

        if isinstance(results, tuple) and isinstance(results[0], dict) and "error" in results[0]:
            return jsonify(results[0]), results[1]

        return jsonify(results)

    except Exception as e:
        app.logger.error(f"Error in /match endpoint: {e}", exc_info=True)
        return jsonify({"error": "An internal server error occurred."}), 500


if __name__ == "__main__":
    # debug=False for production
    app.run(host="0.0.0.0", port=5000, debug=False)