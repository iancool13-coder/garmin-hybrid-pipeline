import os
import json
import base64
from datetime import datetime, timedelta
from fpdf import FPDF
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from playwright.sync_api import sync_playwright

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = os.path.join(BASE_DIR, "garmin_state.json")
TOKEN_FILE = os.path.join(BASE_DIR, "token.json")
PDF_FILE = os.path.join(BASE_DIR, "Training_Plan_Week1.pdf")
HTML_FILE = os.path.join(BASE_DIR, "docs", "index.html")
HISTORY_FILE = os.path.join(BASE_DIR, "docs", "history.json")

if os.environ.get("GARMIN_STATE_B64"):
    with open(STATE_FILE, "wb") as f:
        f.write(base64.b64decode(os.environ["GARMIN_STATE_B64"]))

if os.environ.get("GOOGLE_TOKEN_B64"):
    with open(TOKEN_FILE, "wb") as f:
        f.write(base64.b64decode(os.environ["GOOGLE_TOKEN_B64"]))

print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] >>> STARTING ADAPTIVE HYBRID PIPELINE <<<")

creds = None
if os.path.exists(TOKEN_FILE):
    try:
        creds = Credentials.from_authorized_user_file(TOKEN_FILE)
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
            with open(TOKEN_FILE, "w") as f:
                f.write(creds.to_json())
    except Exception as e:
        print(f"WARNING: Google Drive token refresh failed ({e}). Continuing with Garmin sync only.")
        creds = None

def min_km_to_ms(min_per_km):
    return round(1000.0 / (min_per_km * 60.0), 4)

def fmt_pace_both(min_per_km):
    km_m = int(min_per_km)
    km_s = int(round((min_per_km - km_m) * 60))
    if km_s == 60:
        km_m += 1
        km_s = 0
    min_per_mi = min_per_km * 1.60934
    mi_m = int(min_per_mi)
    mi_s = int(round((min_per_mi - mi_m) * 60))
    if mi_s == 60:
        mi_m += 1
        mi_s = 0
    return f"{km_m}:{km_s:02d}/km ({mi_m}:{mi_s:02d}/mi)"

def vo2max_to_hm_seconds(vo2):
    estimated_sec = 7080 - ((vo2 - 46.0) * 172.0)
    return max(4200, min(9000, int(estimated_sec)))

def get_dynamic_plan(half_marathon_seconds=7070, source_label="Baseline (1:57:50 HM)", telemetry=None):
    base_min_per_km = (half_marathon_seconds / 21.0975) / 60.0

    fartlek_pace = round(base_min_per_km * 0.95, 2)
    base_pace = round(base_min_per_km * 1.12, 2)
    recovery_pace = round(base_min_per_km * 1.22, 2)
    long_pace = round(base_min_per_km * 1.08, 2)

    return {
        "_meta": {
            "hm_seconds": half_marathon_seconds,
            "source": source_label,
            "base_min_km": round(base_min_per_km, 2),
            "telemetry": telemetry or {}
        },
        "Monday": {
            "weekday": 0,
            "type": "run",
            "title": "Sub-2:00 Fartlek Intervals",
            "distance_label": "6.0 mi (9.7 km)",
            "description": "10 min warmup | 8x (3 min Fast Surge + 2 min Easy Jog) | 5 min cooldown",
            "target_pace": fmt_pace_both(fartlek_pace),
            "distance_m": 9656.0,
            "pace_ms_low": min_km_to_ms(fartlek_pace + 0.15),
            "pace_ms_high": min_km_to_ms(fartlek_pace - 0.15)
        },
        "Tuesday": {
            "weekday": 1,
            "type": "lift",
            "title": "Lower Body Power (Rack & Landmine)",
            "distance_label": "45 min Strength",
            "description": (
                "Barbell Back Squats: Warmup + 3x5 @ RPE 8 (225 lb rack)  |  "
                "Landmine RDLs: 3x8-10/leg  |  Plank / Pallof Press: 3x45s"
            )
        },
        "Wednesday": {
            "weekday": 2,
            "type": "run",
            "title": "Sub-2:00 Aerobic Base + Strides",
            "distance_label": "4.0 mi (6.4 km)",
            "description": "4 miles steady aerobic Zone 2 base + 4x100m neuromuscular strides",
            "target_pace": fmt_pace_both(base_pace),
            "distance_m": 6437.0,
            "pace_ms_low": min_km_to_ms(base_pace + 0.15),
            "pace_ms_high": min_km_to_ms(base_pace - 0.15)
        },
        "Thursday": {
            "weekday": 3,
            "type": "lift",
            "title": "Upper Body & Back (Pull-Up Bar & Landmine)",
            "distance_label": "45 min Strength",
            "description": (
                "Pull-Ups (Power Rack): 3xMax (2 RIR)  |  "
                "Landmine Single-Arm Press: 3x8/arm  |  Barbell Bent-Over Rows: 4x6-8"
            )
        },
        "Friday": {
            "weekday": 4,
            "type": "run",
            "title": "Sub-2:00 Active Recovery Jog",
            "distance_label": "3.0 mi (4.8 km)",
            "description": "3 miles conversational recovery flush (strictly easy effort)",
            "target_pace": fmt_pace_both(recovery_pace),
            "distance_m": 4828.0,
            "pace_ms_low": min_km_to_ms(recovery_pace + 0.20),
            "pace_ms_high": min_km_to_ms(recovery_pace - 0.15)
        },
        "Saturday": {
            "weekday": 5,
            "type": "lift",
            "title": "Core Rotational Power & Mobility",
            "distance_label": "30 min Recovery",
            "description": (
                "Landmine Russian Twists: 3x15/side  |  "
                "Hip Flexor Release, Thoracic Opener & Dynamic Flow (15 min)"
            )
        },
        "Sunday": {
            "weekday": 6,
            "type": "run",
            "title": "Sub-2:00 Endurance Long Run",
            "distance_label": "8.0 mi (12.9 km)",
            "description": "8 miles steady-state aerobic endurance builder",
            "target_pace": fmt_pace_both(long_pace),
            "distance_m": 12875.0,
            "pace_ms_low": min_km_to_ms(long_pace + 0.15),
            "pace_ms_high": min_km_to_ms(long_pace - 0.15)
        }
    }

def build_garmin_workout_payload(run_data, workout_id=None):
    if "Fartlek" in run_data["title"]:
        work_high = run_data["pace_ms_high"]
        work_low = run_data["pace_ms_low"]
        rec_high = round(work_low * 0.88, 4)
        rec_low = round(work_low * 0.72, 4)
        steps = [
            {
                "type": "ExecutableStepDTO",
                "stepId": None,
                "stepOrder": 1,
                "stepType": {"stepTypeId": 1, "stepTypeKey": "warmup", "displayOrder": 1},
                "childStepId": None,
                "description": "10 min Easy Warmup",
                "endCondition": {"conditionTypeId": 2, "conditionTypeKey": "time", "displayOrder": 2, "displayable": True},
                "endConditionValue": 600.0,
                "targetType": {"workoutTargetTypeId": 1, "workoutTargetTypeKey": "no.target", "displayOrder": 1}
            },
            {
                "type": "RepeatGroupDTO",
                "stepId": None,
                "stepOrder": 2,
                "stepType": {"stepTypeId": 6, "stepTypeKey": "repeat", "displayOrder": 6},
                "childStepId": 1,
                "numberOfIterations": 8,
                "smartRepeat": False,
                "endCondition": {"conditionTypeId": 7, "conditionTypeKey": "iterations", "displayOrder": 7, "displayable": False},
                "endConditionValue": 8.0,
                "workoutSteps": [
                    {
                        "type": "ExecutableStepDTO",
                        "stepId": None,
                        "stepOrder": 3,
                        "stepType": {"stepTypeId": 3, "stepTypeKey": "interval", "displayOrder": 3},
                        "childStepId": 1,
                        "description": "3 min Fast Fartlek Surge",
                        "endCondition": {"conditionTypeId": 2, "conditionTypeKey": "time", "displayOrder": 2, "displayable": True},
                        "endConditionValue": 180.0,
                        "targetType": {"workoutTargetTypeId": 6, "workoutTargetTypeKey": "pace.zone", "displayOrder": 6},
                        "targetValueOne": work_low,
                        "targetValueTwo": work_high
                    },
                    {
                        "type": "ExecutableStepDTO",
                        "stepId": None,
                        "stepOrder": 4,
                        "stepType": {"stepTypeId": 4, "stepTypeKey": "recovery", "displayOrder": 4},
                        "childStepId": 1,
                        "description": "2 min Easy Recovery Jog",
                        "endCondition": {"conditionTypeId": 2, "conditionTypeKey": "time", "displayOrder": 2, "displayable": True},
                        "endConditionValue": 120.0,
                        "targetType": {"workoutTargetTypeId": 6, "workoutTargetTypeKey": "pace.zone", "displayOrder": 6},
                        "targetValueOne": rec_low,
                        "targetValueTwo": rec_high
                    }
                ]
            },
            {
                "type": "ExecutableStepDTO",
                "stepId": None,
                "stepOrder": 5,
                "stepType": {"stepTypeId": 2, "stepTypeKey": "cooldown", "displayOrder": 2},
                "childStepId": None,
                "description": "5 min Easy Cooldown",
                "endCondition": {"conditionTypeId": 2, "conditionTypeKey": "time", "displayOrder": 2, "displayable": True},
                "endConditionValue": 300.0,
                "targetType": {"workoutTargetTypeId": 1, "workoutTargetTypeKey": "no.target", "displayOrder": 1}
            }
        ]
    elif "Strides" in run_data["title"]:
        stride_high = round(run_data["pace_ms_high"] * 1.28, 4)
        stride_low = round(run_data["pace_ms_high"] * 1.12, 4)
        steps = [
            {
                "type": "ExecutableStepDTO",
                "stepId": None,
                "stepOrder": 1,
                "stepType": {"stepTypeId": 1, "stepTypeKey": "warmup", "displayOrder": 1},
                "childStepId": None,
                "description": "10 min Easy Warmup",
                "endCondition": {"conditionTypeId": 2, "conditionTypeKey": "time", "displayOrder": 2, "displayable": True},
                "endConditionValue": 600.0,
                "targetType": {"workoutTargetTypeId": 1, "workoutTargetTypeKey": "no.target", "displayOrder": 1}
            },
            {
                "type": "ExecutableStepDTO",
                "stepId": None,
                "stepOrder": 2,
                "stepType": {"stepTypeId": 3, "stepTypeKey": "interval", "displayOrder": 3},
                "childStepId": None,
                "description": "4.0 mi Steady Aerobic Zone 2 Base",
                "endCondition": {"conditionTypeId": 3, "conditionTypeKey": "distance", "displayOrder": 3, "displayable": True},
                "endConditionValue": run_data["distance_m"],
                "targetType": {"workoutTargetTypeId": 6, "workoutTargetTypeKey": "pace.zone", "displayOrder": 6},
                "targetValueOne": run_data["pace_ms_low"],
                "targetValueTwo": run_data["pace_ms_high"]
            },
            {
                "type": "RepeatGroupDTO",
                "stepId": None,
                "stepOrder": 3,
                "stepType": {"stepTypeId": 6, "stepTypeKey": "repeat", "displayOrder": 6},
                "childStepId": 1,
                "numberOfIterations": 4,
                "smartRepeat": False,
                "endCondition": {"conditionTypeId": 7, "conditionTypeKey": "iterations", "displayOrder": 7, "displayable": False},
                "endConditionValue": 4.0,
                "workoutSteps": [
                    {
                        "type": "ExecutableStepDTO",
                        "stepId": None,
                        "stepOrder": 4,
                        "stepType": {"stepTypeId": 3, "stepTypeKey": "interval", "displayOrder": 3},
                        "childStepId": 1,
                        "description": "100m Fast Neuromuscular Stride",
                        "endCondition": {"conditionTypeId": 3, "conditionTypeKey": "distance", "displayOrder": 3, "displayable": True},
                        "endConditionValue": 100.0,
                        "targetType": {"workoutTargetTypeId": 6, "workoutTargetTypeKey": "pace.zone", "displayOrder": 6},
                        "targetValueOne": stride_low,
                        "targetValueTwo": stride_high
                    },
                    {
                        "type": "ExecutableStepDTO",
                        "stepId": None,
                        "stepOrder": 5,
                        "stepType": {"stepTypeId": 4, "stepTypeKey": "recovery", "displayOrder": 4},
                        "childStepId": 1,
                        "description": "100m Easy Walk/Jog Recovery",
                        "endCondition": {"conditionTypeId": 3, "conditionTypeKey": "distance", "displayOrder": 3, "displayable": True},
                        "endConditionValue": 100.0,
                        "targetType": {"workoutTargetTypeId": 1, "workoutTargetTypeKey": "no.target", "displayOrder": 1}
                    }
                ]
            },
            {
                "type": "ExecutableStepDTO",
                "stepId": None,
                "stepOrder": 6,
                "stepType": {"stepTypeId": 2, "stepTypeKey": "cooldown", "displayOrder": 2},
                "childStepId": None,
                "description": "5 min Easy Cooldown",
                "endCondition": {"conditionTypeId": 2, "conditionTypeKey": "time", "displayOrder": 2, "displayable": True},
                "endConditionValue": 300.0,
                "targetType": {"workoutTargetTypeId": 1, "workoutTargetTypeKey": "no.target", "displayOrder": 1}
            }
        ]
    else:
        steps = [
            {
                "type": "ExecutableStepDTO",
                "stepId": None,
                "stepOrder": 1,
                "stepType": {"stepTypeId": 1, "stepTypeKey": "warmup", "displayOrder": 1},
                "childStepId": None,
                "description": "10 min Easy Warmup",
                "endCondition": {"conditionTypeId": 2, "conditionTypeKey": "time", "displayOrder": 2, "displayable": True},
                "endConditionValue": 600.0,
                "targetType": {"workoutTargetTypeId": 1, "workoutTargetTypeKey": "no.target", "displayOrder": 1}
            },
            {
                "type": "ExecutableStepDTO",
                "stepId": None,
                "stepOrder": 2,
                "stepType": {"stepTypeId": 3, "stepTypeKey": "interval", "displayOrder": 3},
                "childStepId": None,
                "description": run_data["description"],
                "endCondition": {"conditionTypeId": 3, "conditionTypeKey": "distance", "displayOrder": 3, "displayable": True},
                "endConditionValue": run_data["distance_m"],
                "targetType": {"workoutTargetTypeId": 6, "workoutTargetTypeKey": "pace.zone", "displayOrder": 6},
                "targetValueOne": run_data["pace_ms_low"],
                "targetValueTwo": run_data["pace_ms_high"]
            },
            {
                "type": "ExecutableStepDTO",
                "stepId": None,
                "stepOrder": 3,
                "stepType": {"stepTypeId": 2, "stepTypeKey": "cooldown", "displayOrder": 2},
                "childStepId": None,
                "description": "5 min Easy Cooldown",
                "endCondition": {"conditionTypeId": 2, "conditionTypeKey": "time", "displayOrder": 2, "displayable": True},
                "endConditionValue": 300.0,
                "targetType": {"workoutTargetTypeId": 1, "workoutTargetTypeKey": "no.target", "displayOrder": 1}
            }
        ]

    payload = {
        "sportType": {"sportTypeId": 1, "sportTypeKey": "running", "displayOrder": 1},
        "subSportType": None,
        "workoutName": run_data["title"],
        "description": f"{run_data['description']} ({run_data['target_pace']})",
        "workoutSegments": [
            {
                "segmentOrder": 1,
                "sportType": {"sportTypeId": 1, "sportTypeKey": "running", "displayOrder": 1},
                "workoutSteps": steps
            }
        ]
    }
    if workout_id:
        payload["workoutId"] = workout_id
    return payload

def fetch_live_fitness_and_telemetry(page, prefix, headers):
    telemetry = {
        "vo2_max": "N/A",
        "vo2_max_num": None,
        "rhr": "N/A",
        "rhr_num": None,
        "weekly_miles": "0.0 mi",
        "weekly_miles_num": 0.0,
        "weekly_runs": 0,
        "weekly_buckets": [],
        "avg_4wk_miles": 0.0,
        "load_status": "On Track",
        "load_color": "#22c55e",
        "recent_runs": []
    }
    hm_seconds = 7070
    source_label = "Default Baseline (1:57:50 HM)"
    found_race = False

    act_res = page.evaluate(
        """async ({prefix, headers}) => {
            const reqHeaders = Object.assign({'Accept': 'application/json'}, headers);
            const r = await fetch(`${prefix}/activitylist-service/activities/search/activities?activityType=running&limit=25`, {
                method: 'GET', headers: reqHeaders, credentials: 'include'
            });
            return {status: r.status, body: await r.text()};
        }""",
        {"prefix": prefix, "headers": headers}
    )

    now = datetime.now()
    seven_days_ago = now - timedelta(days=7)
    weekly_meters = 0.0
    weekly_run_count = 0
    bucket_meters = [0.0, 0.0, 0.0, 0.0]
    recent_runs = []

    if act_res["status"] == 200:
        activities = json.loads(act_res["body"])
        for act in activities:
            dist_m = act.get("distance") or 0
            dur_s = act.get("duration") or 0
            start_local = act.get("startTimeLocal") or ""
            avg_hr = act.get("averageHR")
            act_dt = None
            if start_local:
                try:
                    act_dt = datetime.strptime(start_local[:19], "%Y-%m-%d %H:%M:%S")
                    if act_dt >= seven_days_ago:
                        weekly_meters += dist_m
                        weekly_run_count += 1
                    days_ago = (now - act_dt).days
                    if 0 <= days_ago < 28:
                        bucket_meters[days_ago // 7] += dist_m
                except Exception:
                    pass

            name_raw = act.get("activityName") or "Running"
            name = name_raw.lower()
            event_type = (act.get("eventType", {}) or {}).get("typeKey", "")
            is_race = (event_type == "race") or any(k in name for k in ["21k", "half", "10k", "5k", "race", "marathon", "lola"])

            if len(recent_runs) < 6 and dist_m > 200:
                dist_mi = round(dist_m / 1609.34, 2)
                if dur_s > 0:
                    mpm = (dur_s / 60.0) / (dist_m / 1609.34)
                    pm = int(mpm)
                    ps = int(round((mpm - pm) * 60))
                    if ps == 60:
                        pm += 1
                        ps = 0
                    pace_str = f"{pm}:{ps:02d}/mi"
                else:
                    pace_str = "--"
                recent_runs.append({
                    "date": act_dt.strftime("%b %d") if act_dt else start_local[:10],
                    "name": name_raw[:34],
                    "miles": dist_mi,
                    "pace": pace_str,
                    "hr": f"{int(round(avg_hr))} bpm" if avg_hr else "--",
                    "tag": "Race" if is_race else "Run"
                })

            if not found_race:
                if 20800 <= dist_m <= 21500 and dur_s > 3600:
                    mins, secs = divmod(int(dur_s), 60)
                    hrs, mins = divmod(mins, 60)
                    hm_seconds = int(dur_s)
                    source_label = f"Live Race ({name_raw}: {hrs}:{mins:02d}:{secs:02d})"
                    found_race = True
                elif is_race and 4800 <= dist_m <= 10500 and dur_s > 900:
                    equiv_hm = int(dur_s * ((21097.5 / dist_m) ** 1.06))
                    mins, secs = divmod(equiv_hm, 60)
                    hrs, mins = divmod(mins, 60)
                    hm_seconds = equiv_hm
                    source_label = f"Scaled Race ({name_raw} -> {hrs}:{mins:02d}:{secs:02d})"
                    found_race = True

    wk_mi = round(weekly_meters / 1609.34, 1)
    telemetry["weekly_miles"] = f"{wk_mi} mi"
    telemetry["weekly_miles_num"] = wk_mi
    telemetry["weekly_runs"] = weekly_run_count
    telemetry["recent_runs"] = recent_runs

    bucket_labels = ["3 wks ago", "2 wks ago", "Last wk", "This wk"]
    telemetry["weekly_buckets"] = [
        {"label": bucket_labels[3 - i], "miles": round(bucket_meters[i] / 1609.34, 1)}
        for i in [3, 2, 1, 0]
    ]
    avg_4wk = round(sum(b["miles"] for b in telemetry["weekly_buckets"]) / 4.0, 1)
    telemetry["avg_4wk_miles"] = avg_4wk
    if wk_mi < 12.0:
        telemetry["load_status"] = "Under-Volume"
        telemetry["load_color"] = "#f59e0b"
    elif avg_4wk > 0 and wk_mi > avg_4wk * 1.20:
        telemetry["load_status"] = "High Ramp"
        telemetry["load_color"] = "#ef4444"
    else:
        telemetry["load_status"] = "On Track"
        telemetry["load_color"] = "#22c55e"

    today_str = now.strftime("%Y-%m-%d")
    vo2_res = page.evaluate(
        """async ({prefix, headers, todayStr}) => {
            const reqHeaders = Object.assign({'Accept': 'application/json'}, headers);
            const r = await fetch(`${prefix}/metrics-service/metrics/maxmet/latest/${todayStr}`, {
                method: 'GET', headers: reqHeaders, credentials: 'include'
            });
            return {status: r.status, body: await r.text()};
        }""",
        {"prefix": prefix, "headers": headers, "todayStr": today_str}
    )

    if vo2_res["status"] == 200 and vo2_res["body"]:
        try:
            vo2_data = json.loads(vo2_res["body"])
            if isinstance(vo2_data, list) and vo2_data:
                vo2_data = vo2_data[0]
            generic = vo2_data.get("generic") or {}
            vo2_val = generic.get("vo2MaxPreciseValue") or generic.get("vo2MaxValue")
            if vo2_val:
                v_num = round(float(vo2_val), 1)
                telemetry["vo2_max"] = f"{v_num}"
                telemetry["vo2_max_num"] = v_num
                if not found_race:
                    hm_seconds = vo2max_to_hm_seconds(v_num)
                    source_label = f"Watch VO2 Max ({telemetry['vo2_max']})"
        except Exception:
            pass

    rhr_res = page.evaluate(
        """async ({prefix, headers, todayStr}) => {
            const reqHeaders = Object.assign({'Accept': 'application/json'}, headers);
            const r = await fetch(`${prefix}/userstats-service/wellness/daily/${todayStr}?fromDate=${todayStr}&untilDate=${todayStr}`, {
                method: 'GET', headers: reqHeaders, credentials: 'include'
            });
            return {status: r.status, body: await r.text()};
        }""",
        {"prefix": prefix, "headers": headers, "todayStr": today_str}
    )
    if rhr_res["status"] == 200 and rhr_res["body"]:
        try:
            rhr_data = json.loads(rhr_res["body"])
            if isinstance(rhr_data, list) and rhr_data:
                rhr_data = rhr_data[0]
            rhr_val = rhr_data.get("restingHeartRate")
            if rhr_val:
                telemetry["rhr"] = f"{rhr_val} bpm"
                telemetry["rhr_num"] = int(rhr_val)
        except Exception:
            pass

    return hm_seconds, source_label, telemetry

def sanitize_pdf_text(text):
    return (
        str(text)
        .replace("—", "-")
        .replace("–", "-")
        .replace("’", "'")
        .replace("“", '"')
        .replace("”", '"')
        .replace("→", "->")
        .encode("latin-1", "replace")
        .decode("latin-1")
    )

def generate_pdf(training_plan, sync_stats=None):
    meta = training_plan.get("_meta", {})
    telemetry = meta.get("telemetry", {})
    sync_stats = sync_stats or {}

    hm_sec = meta.get("hm_seconds", 7070)
    hrs, rem = divmod(hm_sec, 3600)
    mins, secs = divmod(rem, 60)
    proj_hm_str = f"{hrs}:{mins:02d}:{secs:02d}"

    pdf = FPDF(orientation="P", unit="mm", format="Letter")
    pdf.set_auto_page_break(auto=False)
    pdf.add_page()

    pdf.set_fill_color(17, 24, 39)
    pdf.rect(10, 10, 195.9, 24, "F")

    pdf.set_xy(14, 13)
    pdf.set_font("Helvetica", "B", 15)
    pdf.set_text_color(255, 255, 255)
    pdf.cell(130, 7, "HYBRID PERFORMANCE & SUB-2:00 DASHBOARD", ln=False)

    pdf.set_font("Helvetica", "B", 9)
    pdf.set_text_color(96, 165, 250)
    pdf.cell(57.9, 7, f"SYNCED: {datetime.now().strftime('%b %d, %Y').upper()}", align="R", ln=True)

    pdf.set_x(14)
    pdf.set_font("Helvetica", "", 9)
    pdf.set_text_color(209, 213, 219)
    cal_text = sanitize_pdf_text(f"Calibration: {meta.get('source', 'Baseline')}  |  4-Day Run + 3-Day Home Strength Split")
    pdf.cell(187.9, 6, cal_text, ln=True)

    kpis = [
        ("PROJECTED HM", proj_hm_str, "Goal: < 2:00:00", (22, 101, 52), (240, 253, 244)),
        ("PLANNED / 7D ACTUAL", f"21.0 mi / {telemetry.get('weekly_miles', '0.0 mi')}", f"{telemetry.get('weekly_runs', 0)} runs logged (7d)", (30, 64, 175), (239, 246, 255)),
        ("WATCH VO2 MAX", str(telemetry.get("vo2_max", "N/A")), "Garmin Forerunner 165", (107, 33, 168), (250, 245, 255)),
        ("RESTING HR / SYNC", f"{telemetry.get('rhr', 'N/A')}", f"+{sync_stats.get('scheduled', 0)} new / {sync_stats.get('skipped', 0)} active", (146, 64, 14), (255, 251, 235)),
    ]

    card_w = 46.7
    gap = 3.0
    y_kpi = 37
    for idx, (label, val, sub, accent_rgb, bg_rgb) in enumerate(kpis):
        x = 10 + idx * (card_w + gap)
        pdf.set_fill_color(*bg_rgb)
        pdf.set_draw_color(*accent_rgb)
        pdf.set_line_width(0.3)
        pdf.rect(x, y_kpi, card_w, 19, "DF")

        pdf.set_xy(x + 2.5, y_kpi + 2)
        pdf.set_font("Helvetica", "B", 7)
        pdf.set_text_color(*accent_rgb)
        pdf.cell(card_w - 5, 4, sanitize_pdf_text(label), ln=True)

        pdf.set_x(x + 2.5)
        pdf.set_font("Helvetica", "B", 11)
        pdf.set_text_color(17, 24, 39)
        pdf.cell(card_w - 5, 6, sanitize_pdf_text(val), ln=True)

        pdf.set_x(x + 2.5)
        pdf.set_font("Helvetica", "", 7.5)
        pdf.set_text_color(75, 85, 99)
        pdf.cell(card_w - 5, 4, sanitize_pdf_text(sub), ln=True)

    y_curr = 60
    pdf.set_xy(10, y_curr)
    pdf.set_font("Helvetica", "B", 10)
    pdf.set_text_color(31, 41, 55)
    pdf.cell(120, 6, "WEEKLY ROLLING SCHEDULE (AUTO-SYNCED TO GARMIN CONNECT)", ln=False)
    pdf.set_font("Helvetica", "I", 8)
    pdf.set_text_color(107, 114, 128)
    pdf.cell(75.9, 6, "Equipment: Power Rack, 225 lb Barbell, Landmine", align="R", ln=True)

    y_curr += 7
    row_h = 26.5

    for day, data in training_plan.items():
        if day.startswith("_"):
            continue
        is_run = data["type"] == "run"

        if is_run:
            bg = (248, 250, 252)
            border = (59, 130, 246)
            badge_bg = (37, 99, 235)
            badge_txt = "GARMIN RUN"
        else:
            bg = (252, 250, 248)
            border = (217, 119, 6)
            badge_bg = (180, 83, 9)
            badge_txt = "HOME LIFT"

        pdf.set_fill_color(*bg)
        pdf.set_draw_color(209, 213, 219)
        pdf.set_line_width(0.25)
        pdf.rect(10, y_curr, 195.9, row_h, "DF")

        pdf.set_fill_color(*border)
        pdf.rect(10, y_curr, 2.5, row_h, "F")

        pdf.set_xy(15, y_curr + 2.5)
        pdf.set_font("Helvetica", "B", 10)
        pdf.set_text_color(17, 24, 39)
        pdf.cell(26, 5.5, day.upper(), ln=False)

        pdf.set_fill_color(*badge_bg)
        pdf.set_text_color(255, 255, 255)
        pdf.set_font("Helvetica", "B", 7)
        pdf.cell(23, 5, badge_txt, align="C", fill=True, ln=False)

        pdf.set_xy(67, y_curr + 2.5)
        pdf.set_font("Helvetica", "B", 10)
        pdf.set_text_color(17, 24, 39)
        pdf.cell(92, 5.5, sanitize_pdf_text(data["title"]), ln=False)

        pdf.set_font("Helvetica", "B", 8.5)
        pdf.set_text_color(*badge_bg)
        pdf.cell(43.9, 5.5, sanitize_pdf_text(data.get("distance_label", "")), align="R", ln=True)

        pdf.set_xy(15, y_curr + 9.5)
        pdf.set_font("Helvetica", "", 8.8)
        pdf.set_text_color(55, 65, 81)
        pdf.cell(187, 5, sanitize_pdf_text(data["description"]), ln=True)

        pdf.set_xy(15, y_curr + 16.5)
        if is_run:
            pdf.set_font("Helvetica", "B", 8.5)
            pdf.set_text_color(29, 78, 216)
            pdf.cell(125, 5, sanitize_pdf_text(f"Target Pace Zone: {data['target_pace']}"), ln=False)
            pdf.set_font("Helvetica", "I", 8)
            pdf.set_text_color(22, 101, 52)
            pdf.cell(62, 5, "Status: Pushed to Watch Calendar", align="R", ln=True)
        else:
            pdf.set_font("Helvetica", "I", 8)
            pdf.set_text_color(120, 53, 15)
            pdf.cell(187, 5, "Focus: Force production, posterior chain resilience & injury prevention", ln=True)

        y_curr += row_h + 2.2

    pdf.set_xy(10, 268)
    pdf.set_font("Helvetica", "I", 7.5)
    pdf.set_text_color(107, 114, 128)
    pdf.cell(195.9, 4, "Automated via GitHub Actions Cloud Pipeline  |  Next Scheduled Recalibration: Sunday 8:00 PM AST", align="C")

    pdf.output(PDF_FILE)
    print(f"Upgraded Dashboard PDF generated successfully (Calibration: {meta.get('source')}).")

def generate_web_dashboard(training_plan, sync_stats=None):
    import html as html_lib

    os.makedirs(os.path.dirname(HTML_FILE), exist_ok=True)
    meta = training_plan.get("_meta", {})
    telemetry = meta.get("telemetry", {})
    sync_stats = sync_stats or {}
    hm_sec = int(meta.get("hm_seconds", 7070))
    source_label = meta.get("source", "Baseline")

    def fmt_hms(sec):
        h, rem = divmod(int(sec), 3600)
        m, s = divmod(rem, 60)
        return f"{h}:{m:02d}:{s:02d}"

    def fmt_ms(sec):
        m, s = divmod(int(round(sec)), 60)
        return f"{m}:{s:02d}"

    def paces_for_hm(sec):
        base_km = (sec / 21.0975) / 60.0
        return (
            fmt_pace_both(round(base_km * 0.95, 2)),
            fmt_pace_both(round(base_km * 1.12, 2)),
            fmt_pace_both(round(base_km * 1.08, 2)),
        )

    proj_hm = fmt_hms(hm_sec)

    history = []
    if os.path.exists(HISTORY_FILE):
        try:
            history = json.load(open(HISTORY_FILE, "r", encoding="utf-8"))
        except Exception:
            history = []

    today_iso = datetime.now().strftime("%Y-%m-%d")
    prev = next((h for h in reversed(history) if h.get("date") != today_iso), None)

    snapshot = {
        "date": today_iso,
        "hm_seconds": hm_sec,
        "vo2_max": telemetry.get("vo2_max_num"),
        "rhr": telemetry.get("rhr_num"),
        "weekly_miles": telemetry.get("weekly_miles_num", 0.0),
        "source": source_label
    }
    if history and history[-1].get("date") == today_iso:
        history[-1] = snapshot
    else:
        history.append(snapshot)
    history = history[-26:]
    with open(HISTORY_FILE, "w", encoding="utf-8") as hf:
        json.dump(history, hf, indent=2)

    def delta_badge(curr, old, unit="", invert=False):
        if curr is None or old is None:
            return ""
        diff = round(curr - old, 1)
        if diff == 0:
            return '<span class="delta flat">0' + unit + ' vs prev</span>'
        good = (diff < 0) if invert else (diff > 0)
        cls = "up" if good else "down"
        sign = "+" if diff > 0 else ""
        val_str = f"{int(diff)}" if isinstance(curr, int) and isinstance(old, int) else f"{diff:.1f}"
        return f'<span class="delta {cls}">{sign}{val_str}{unit} vs prev</span>'

    hm_delta = ""
    if prev and prev.get("hm_seconds") is not None:
        d_sec = hm_sec - int(prev["hm_seconds"])
        if d_sec != 0:
            cls = "up" if d_sec < 0 else "down"
            sign = "-" if d_sec < 0 else "+"
            hm_delta = f'<span class="delta {cls}">{sign}{fmt_ms(abs(d_sec))} vs prev</span>'

    vo2_delta = delta_badge(telemetry.get("vo2_max_num"), prev.get("vo2_max") if prev else None)
    rhr_delta = delta_badge(telemetry.get("rhr_num"), prev.get("rhr") if prev else None, " bpm", invert=True)
    mi_delta = delta_badge(telemetry.get("weekly_miles_num"), prev.get("weekly_miles") if prev else None, " mi")

    buckets = telemetry.get("weekly_buckets") or [
        {"label": "3 wks ago", "miles": 0.0},
        {"label": "2 wks ago", "miles": 0.0},
        {"label": "Last wk", "miles": 0.0},
        {"label": "This wk", "miles": telemetry.get("weekly_miles_num", 0.0)},
    ]
    max_scale = max(24.0, max(b["miles"] for b in buckets) + 2.0)
    target_pct = round((21.0 / max_scale) * 100, 1)
    bars_html = ""
    for b in buckets:
        pct = min(100.0, round((b["miles"] / max_scale) * 100, 1))
        color = "#22c55e" if b["miles"] >= 18.0 else ("#3b82f6" if b["miles"] >= 12.0 else "#f59e0b")
        bars_html += f"""
        <div class="bar-col">
          <div class="bar-val">{b["miles"]} mi</div>
          <div class="bar-track">
            <div class="bar-fill" style="height:{pct}%; background:{color};"></div>
          </div>
          <div class="bar-lbl">{b["label"]}</div>
        </div>"""

    runs_rows = ""
    for r in telemetry.get("recent_runs", []):
        tag_cls = "tag-race" if r["tag"] == "Race" else "tag-run"
        runs_rows += f"""
        <tr>
          <td>{html_lib.escape(r["date"])}</td>
          <td>{html_lib.escape(r["name"])}</td>
          <td>{r["miles"]} mi</td>
          <td>{html_lib.escape(r["pace"])}</td>
          <td>{html_lib.escape(r["hr"])}</td>
          <td><span class="tag {tag_cls}">{r["tag"]}</span></td>
        </tr>"""
    if not runs_rows:
        runs_rows = '<tr><td colspan="6" style="color:var(--muted);text-align:center;">No recent runs logged in Garmin Connect.</td></tr>'

    if source_label.startswith("Live Race"):
        active_tier = 1
    elif source_label.startswith("Scaled Race"):
        active_tier = 2
    elif source_label.startswith("Watch VO2 Max"):
        active_tier = 3
    else:
        active_tier = 4

    tiers = [
        (1, "1. Live HM Race", "Exact finish time from a logged 21K"),
        (2, "2. Scaled 5K / 10K", "Riegel-scaled race (x1.06 exponent)"),
        (3, "3. Watch VO2 Max", "Auto-estimated from Forerunner 165"),
        (4, "4. Baseline", "Default 1:57:50 half marathon anchor"),
    ]
    tiers_html = ""
    for idx, t_name, t_desc in tiers:
        active_cls = "tier active" if idx == active_tier else "tier"
        tiers_html += f'<div class="{active_cls}"><div class="t-name">{t_name}</div><div class="t-desc">{t_desc}</div></div>'

    curr_f, curr_b, curr_l = paces_for_hm(hm_sec)
    vo2_bump_hm = max(4200, hm_sec - 172)
    b1_f, b1_b, b1_l = paces_for_hm(vo2_bump_hm)
    next_race_hm = 6900 if hm_sec > 7020 else max(4200, hm_sec - 300)
    b2_f, b2_b, b2_l = paces_for_hm(next_race_hm)
    req_10k = next_race_hm / ((21097.5 / 10000.0) ** 1.06)
    req_5k = next_race_hm / ((21097.5 / 5000.0) ** 1.06)

    cards_html = ""
    for day, data in training_plan.items():
        if day.startswith("_"):
            continue
        is_run = data["type"] == "run"
        badge = "GARMIN RUN" if is_run else "HOME LIFT"
        accent = "#3b82f6" if is_run else "#f59e0b"
        pace_line = (
            f'<div class="pace">Target Pace: {data["target_pace"]}</div>'
            if is_run
            else '<div class="pace lift-note">Power Rack &bull; 225 lb Barbell &bull; Landmine</div>'
        )
        cards_html += f"""
        <div class="card" style="border-left: 4px solid {accent};">
            <div class="card-top">
                <div>
                    <span class="day">{day}</span>
                    <span class="badge" style="background:{accent};">{badge}</span>
                </div>
                <span class="dist" style="color:{accent};">{data.get("distance_label", "")}</span>
            </div>
            <h3>{html_lib.escape(data["title"])}</h3>
            <p>{html_lib.escape(data["description"])}</p>
            {pace_line}
        </div>
        """

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Hybrid Sub-2:00 Dashboard</title>
<style>
  :root {{ --bg: #0f172a; --card: #1e293b; --text: #f8fafc; --muted: #94a3b8; --border: #334155; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: var(--bg); color: var(--text); margin: 0; padding: 16px; }}
  .container {{ max-width: 860px; margin: 0 auto; }}
  header {{ background: #111827; padding: 20px; border-radius: 12px; border: 1px solid var(--border); margin-bottom: 16px; }}
  header h1 {{ margin: 0 0 6px; font-size: 1.35rem; }}
  header .sub {{ color: var(--muted); font-size: 0.85rem; }}
  .kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(175px, 1fr)); gap: 10px; margin-bottom: 18px; }}
  .kpi {{ background: var(--card); padding: 14px; border-radius: 10px; border: 1px solid var(--border); }}
  .kpi .lbl {{ font-size: 0.7rem; font-weight: 700; color: #60a5fa; letter-spacing: 0.05em; }}
  .kpi .val {{ font-size: 1.25rem; font-weight: 700; margin: 4px 0; }}
  .kpi .det {{ font-size: 0.78rem; color: var(--muted); }}
  .delta {{ display: inline-block; margin-top: 4px; font-size: 0.72rem; font-weight: 600; padding: 2px 6px; border-radius: 4px; }}
  .delta.up {{ background: rgba(34,197,94,0.16); color: #4ade80; }}
  .delta.down {{ background: rgba(239,68,68,0.16); color: #f87171; }}
  .delta.flat {{ background: rgba(148,163,184,0.16); color: #cbd5e1; }}
  .panel {{ background: var(--card); padding: 16px; border-radius: 12px; border: 1px solid var(--border); margin-bottom: 16px; }}
  .panel-head {{ display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px; margin-bottom: 12px; }}
  .panel h2 {{ margin: 0; font-size: 1.02rem; }}
  .pill {{ font-size: 0.74rem; font-weight: 700; padding: 4px 9px; border-radius: 999px; color: #0f172a; }}
  .chart-wrap {{ position: relative; display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; align-items: end; padding-top: 10px; margin-bottom: 14px; }}
  .target-line {{ position: absolute; left: 0; right: 0; border-top: 1px dashed #60a5fa; pointer-events: none; }}
  .target-tag {{ position: absolute; right: 0; top: -16px; font-size: 0.68rem; color: #60a5fa; }}
  .bar-col {{ display: flex; flex-direction: column; align-items: center; gap: 6px; }}
  .bar-val {{ font-size: 0.78rem; font-weight: 600; color: #e2e8f0; }}
  .bar-track {{ width: 100%; max-width: 72px; height: 110px; background: #0f172a; border-radius: 6px; display: flex; align-items: flex-end; overflow: hidden; border: 1px solid var(--border); }}
  .bar-fill {{ width: 100%; border-radius: 4px 4px 0 0; }}
  .bar-lbl {{ font-size: 0.75rem; color: var(--muted); }}
  .table-scroll {{ overflow-x: auto; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 0.82rem; }}
  th, td {{ text-align: left; padding: 8px 6px; border-bottom: 1px solid var(--border); }}
  th {{ color: var(--muted); font-size: 0.72rem; text-transform: uppercase; letter-spacing: 0.04em; }}
  .tag {{ font-size: 0.68rem; font-weight: 700; padding: 2px 6px; border-radius: 4px; }}
  .tag-race {{ background: rgba(245,158,11,0.2); color: #fbbf24; }}
  .tag-run {{ background: rgba(59,130,246,0.2); color: #60a5fa; }}
  .tiers {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 8px; margin-bottom: 12px; }}
  .tier {{ background: #0f172a; border: 1px solid var(--border); border-radius: 8px; padding: 10px; opacity: 0.65; }}
  .tier.active {{ border-color: #3b82f6; opacity: 1; box-shadow: 0 0 0 1px #3b82f6; }}
  .t-name {{ font-size: 0.8rem; font-weight: 700; color: #f8fafc; margin-bottom: 3px; }}
  .t-desc {{ font-size: 0.73rem; color: var(--muted); }}
  .mults {{ font-size: 0.78rem; color: #cbd5e1; margin-bottom: 12px; padding: 8px 10px; background: #0f172a; border-radius: 8px; border: 1px solid var(--border); }}
  .section-title {{ font-size: 0.9rem; font-weight: 700; color: var(--muted); text-transform: uppercase; letter-spacing: 0.05em; margin: 18px 0 10px; }}
  .card {{ background: var(--card); padding: 16px; border-radius: 10px; margin-bottom: 12px; border: 1px solid var(--border); }}
  .card-top {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; }}
  .day {{ font-weight: 700; font-size: 0.95rem; margin-right: 8px; }}
  .badge {{ font-size: 0.68rem; font-weight: 700; padding: 3px 7px; border-radius: 4px; color: #fff; }}
  .dist {{ font-weight: 700; font-size: 0.85rem; }}
  .card h3 {{ margin: 4px 0 6px; font-size: 1.05rem; }}
  .card p {{ margin: 0 0 8px; color: #cbd5e1; font-size: 0.9rem; line-height: 1.4; }}
  .pace {{ font-size: 0.85rem; font-weight: 600; color: #60a5fa; }}
  .lift-note {{ color: #fbbf24; }}
  footer {{ text-align: center; color: var(--muted); font-size: 0.78rem; margin-top: 20px; }}
</style>
</head>
<body>
<div class="container">
  <header>
    <h1>Hybrid Performance &amp; Sub-2:00 Dashboard</h1>
    <div class="sub">Updated {datetime.now().strftime("%b %d, %Y at %I:%M %p")} &bull; {html_lib.escape(source_label)}</div>
  </header>

  <div class="kpis">
    <div class="kpi"><div class="lbl">PROJECTED HM</div><div class="val">{proj_hm}</div><div class="det">Target: &lt; 2:00:00</div>{hm_delta}</div>
    <div class="kpi"><div class="lbl">7D LOGGED / PLAN</div><div class="val">{telemetry.get("weekly_miles", "0.0 mi")} / 21 mi</div><div class="det">{telemetry.get("weekly_runs", 0)} runs &bull; 4wk avg {telemetry.get("avg_4wk_miles", 0.0)} mi</div>{mi_delta}</div>
    <div class="kpi"><div class="lbl">WATCH VO2 MAX</div><div class="val">{telemetry.get("vo2_max", "N/A")}</div><div class="det">Forerunner 165</div>{vo2_delta}</div>
    <div class="kpi"><div class="lbl">RESTING HR</div><div class="val">{telemetry.get("rhr", "N/A")}</div><div class="det">+{sync_stats.get("scheduled", 0)} new / {sync_stats.get("skipped", 0)} active</div>{rhr_delta}</div>
  </div>

  <div class="panel">
    <div class="panel-head">
      <h2>Past Metrics &amp; 4-Week Volume</h2>
      <span class="pill" style="background:{telemetry.get("load_color", "#22c55e")};">Load: {telemetry.get("load_status", "On Track")}</span>
    </div>
    <div class="chart-wrap">
      <div class="target-line" style="bottom: calc(22px + {target_pct}% * 1.1);"><span class="target-tag">21.0 mi target</span></div>
      {bars_html}
    </div>
    <div class="table-scroll">
      <table>
        <thead><tr><th>Date</th><th>Activity</th><th>Dist</th><th>Avg Pace</th><th>Avg HR</th><th>Type</th></tr></thead>
        <tbody>{runs_rows}</tbody>
      </table>
    </div>
  </div>

  <div class="panel">
    <div class="panel-head">
      <h2>How Your Adaptive Pipeline Updates</h2>
      <span style="font-size:0.78rem;color:var(--muted);">Active Tier Highlighted</span>
    </div>
    <div class="tiers">{tiers_html}</div>
    <div class="mults"><strong>Pace Multipliers from HM Pace:</strong> Fartlek <code>0.95x</code> &bull; Long Run <code>1.08x</code> &bull; Aerobic Base <code>1.12x</code> &bull; Recovery <code>1.22x</code></div>
    <div class="table-scroll">
      <table>
        <thead><tr><th>Milestone / Trigger</th><th>Proj HM</th><th>Fartlek Pace</th><th>Base Pace</th><th>Long Run Pace</th></tr></thead>
        <tbody>
          <tr><td><strong>Current Active Plan</strong></td><td>{proj_hm}</td><td>{curr_f}</td><td>{curr_b}</td><td>{curr_l}</td></tr>
          <tr><td><strong>+1.0 Watch VO2 Max</strong></td><td>{fmt_hms(vo2_bump_hm)}</td><td>{b1_f}</td><td>{b1_b}</td><td>{b1_l}</td></tr>
          <tr><td><strong>Race Unlock ({fmt_ms(req_5k)} 5K / {fmt_ms(req_10k)} 10K)</strong></td><td>{fmt_hms(next_race_hm)}</td><td>{b2_f}</td><td>{b2_b}</td><td>{b2_l}</td></tr>
        </tbody>
      </table>
    </div>
  </div>

  <div class="section-title">Weekly Rolling Schedule</div>
  {cards_html}
  <footer>Auto-synced every Sunday 8:00 PM AST via GitHub Actions &bull; History snapshots logged in docs/history.json</footer>
</div>
</body>
</html>"""
    with open(HTML_FILE, "w", encoding="utf-8") as f:
        f.write(html)
    print("Web dashboard + analytics generated at docs/index.html")

def run_pipeline():
    if not os.path.exists(STATE_FILE):
        print("ERROR: garmin_state.json missing.")
        return

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--disable-blink-features=AutomationControlled"]
        )
        context = browser.new_context(
            storage_state=STATE_FILE,
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        )
        page = context.new_page()

        captured = {"prefix": None, "headers": {}}
        allowed_keys = {"connect-csrf-token", "nk", "x-app-ver", "x-lang", "di-backend", "authorization"}

        def capture_request(request):
            if "connect.garmin.com" in request.url and ("/gc-api/" in request.url or "/modern/proxy/" in request.url):
                hdrs = request.headers
                if any(k in hdrs for k in ["authorization", "connect-csrf-token", "di-backend"]):
                    if "/gc-api/" in request.url:
                        captured["prefix"] = "https://connect.garmin.com/gc-api"
                    elif "/modern/proxy/" in request.url:
                        captured["prefix"] = "https://connect.garmin.com/modern/proxy"
                    for k, v in hdrs.items():
                        if k.lower() in allowed_keys:
                            captured["headers"][k.lower()] = v

        page.on("request", capture_request)

        try:
            page.goto("https://connect.garmin.com/app/calendar")
            page.wait_for_timeout(7000)

            if "signin" in page.url or "sso" in page.url:
                print("ALERT: Garmin session expired. Re-run locally once and update GARMIN_STATE_B64 secret.")
                return

            if not captured["prefix"]:
                captured["prefix"] = "https://connect.garmin.com/gc-api"

            hm_seconds, source_label, telemetry = fetch_live_fitness_and_telemetry(page, captured["prefix"], captured["headers"])
            print(f"Fitness Calibration -> {source_label} | Telemetry -> {telemetry}")
            training_plan = get_dynamic_plan(hm_seconds, source_label, telemetry)

            existing_res = page.evaluate(
                """async ({prefix, headers}) => {
                    const reqHeaders = Object.assign({'Accept': 'application/json', 'Content-Type': 'application/json'}, headers);
                    const r = await fetch(`${prefix}/workout-service/workouts?start=1&limit=100`, {
                        method: 'GET', headers: reqHeaders, credentials: 'include'
                    });
                    return {status: r.status, body: await r.text()};
                }""",
                {"prefix": captured["prefix"], "headers": captured["headers"]}
            )

            plan_titles = {
                data["title"]
                for day_name, data in training_plan.items()
                if not day_name.startswith("_") and data["type"] == "run"
            }

            if existing_res["status"] == 200:
                for w in json.loads(existing_res["body"]):
                    w_name = w.get("workoutName", "")
                    w_id = w.get("workoutId")
                    if w_name in plan_titles or w_name.startswith("Sub-2:00 "):
                        del_res = page.evaluate(
                            """async ({prefix, headers, workoutId}) => {
                                const reqHeaders = Object.assign({'Accept': 'application/json'}, headers);
                                const r = await fetch(`${prefix}/workout-service/workout/${workoutId}`, {
                                    method: 'DELETE', headers: reqHeaders, credentials: 'include'
                                });
                                return {status: r.status};
                            }""",
                            {"prefix": captured["prefix"], "headers": captured["headers"], "workoutId": w_id}
                        )
                        print(f"  [CLEANUP] Deleted old/duplicate workout '{w_name}' (ID: {w_id}) -> Status {del_res['status']}")
            else:
                print(f"Workouts list check returned status {existing_res['status']}")
                return

            workout_ids = {}
            for day_name, data in training_plan.items():
                if day_name.startswith("_") or data["type"] != "run":
                    continue
                title = data["title"]
                payload = build_garmin_workout_payload(data)
                create_res = page.evaluate(
                    """async ({prefix, headers, payload}) => {
                        const reqHeaders = Object.assign({'Accept': 'application/json', 'Content-Type': 'application/json'}, headers);
                        const r = await fetch(`${prefix}/workout-service/workout`, {
                            method: 'POST', headers: reqHeaders, credentials: 'include', body: JSON.stringify(payload)
                        });
                        return {status: r.status, body: await r.text()};
                    }""",
                    {"prefix": captured["prefix"], "headers": captured["headers"], "payload": payload}
                )
                if create_res["status"] in (200, 201):
                    w_id = json.loads(create_res["body"]).get("workoutId")
                    workout_ids[data["weekday"]] = w_id
                    print(f"  [TEMPLATE] Created clean '{title}' (ID: {w_id}) -> {data['target_pace']}")

            today = datetime.now().date()
            end_date = today + timedelta(days=21)
            months_to_check = {(today.year, today.month - 1), (end_date.year, end_date.month - 1)}
            already_scheduled = set()

            for yr, mo in months_to_check:
                cal_res = page.evaluate(
                    """async ({prefix, headers, yr, mo}) => {
                        const reqHeaders = Object.assign({'Accept': 'application/json'}, headers);
                        const r = await fetch(`${prefix}/calendar-service/year/${yr}/month/${mo}`, {
                            method: 'GET', headers: reqHeaders, credentials: 'include'
                        });
                        return {status: r.status, body: await r.text()};
                    }""",
                    {"prefix": captured["prefix"], "headers": captured["headers"], "yr": yr, "mo": mo}
                )
                if cal_res["status"] == 200:
                    cal_data = json.loads(cal_res["body"])
                    for item in cal_data.get("calendarItems", []):
                        if item.get("itemType") == "workout":
                            already_scheduled.add((item.get("date"), item.get("workoutId")))

            scheduled_count = 0
            skipped_count = 0
            for offset in range(0, 22):
                target_date = today + timedelta(days=offset)
                wkday = target_date.weekday()
                if wkday in workout_ids and workout_ids[wkday]:
                    w_id = workout_ids[wkday]
                    date_str = target_date.strftime("%Y-%m-%d")
                    if (date_str, w_id) in already_scheduled:
                        skipped_count += 1
                        continue
                    sched_res = page.evaluate(
                        """async ({prefix, headers, workoutId, dateStr}) => {
                            const reqHeaders = Object.assign({'Accept': 'application/json', 'Content-Type': 'application/json'}, headers);
                            const r = await fetch(`${prefix}/workout-service/schedule/${workoutId}`, {
                                method: 'POST', headers: reqHeaders, credentials: 'include', body: JSON.stringify({date: dateStr})
                            });
                            return {status: r.status, body: await r.text()};
                        }""",
                        {"prefix": captured["prefix"], "headers": captured["headers"], "workoutId": w_id, "dateStr": date_str}
                    )
                    if sched_res["status"] in (200, 201, 204):
                        print(f"  [OK] Newly scheduled workout ID {w_id} on {date_str}")
                        scheduled_count += 1

            print(f"Sync summary -> Newly scheduled: {scheduled_count} | Already on calendar (skipped): {skipped_count}")
            context.storage_state(path=STATE_FILE)

            generate_pdf(training_plan, sync_stats={"scheduled": scheduled_count, "skipped": skipped_count})
            generate_web_dashboard(training_plan, sync_stats={"scheduled": scheduled_count, "skipped": skipped_count})

            if creds:
                service = build("drive", "v3", credentials=creds)
                folder_name = "training plans"
                folder_res = service.files().list(
                    q=f"name='{folder_name}' and mimeType='application/vnd.google-apps.folder' and trashed=false",
                    fields="files(id)"
                ).execute()
                folders = folder_res.get("files", [])
                if folders:
                    folder_id = folders[0]["id"]
                else:
                    folder_meta = {"name": folder_name, "mimeType": "application/vnd.google-apps.folder"}
                    folder_id = service.files().create(body=folder_meta, fields="id").execute().get("id")

                media = MediaFileUpload(PDF_FILE, mimetype="application/pdf")
                results = service.files().list(
                    q=f"name='Training_Plan_Week1.pdf' and '{folder_id}' in parents and trashed=false",
                    orderBy="modifiedTime desc",
                    fields="files(id)"
                ).execute()
                files = results.get("files", [])
                if files:
                    service.files().update(fileId=files[0]["id"], media_body=media).execute()
                    print(f"Updated Training_Plan_Week1.pdf inside '{folder_name}'.")
                    for dup in files[1:]:
                        service.files().update(fileId=dup["id"], body={"trashed": True}).execute()
                        print("Moved duplicate Training_Plan_Week1.pdf to trash.")
                else:
                    file_metadata = {"name": "Training_Plan_Week1.pdf", "parents": [folder_id]}
                    service.files().create(body=file_metadata, media_body=media, fields="id").execute()
                    print(f"Created Training_Plan_Week1.pdf inside '{folder_name}'.")

        except Exception as e:
            print(f"Pipeline error: {e}")
        finally:
            browser.close()

if __name__ == "__main__":
    run_pipeline()
