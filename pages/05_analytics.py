"""Analytics & Readiness Dashboard (Plotly charts + empty states + CSV export)."""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from core.auth import get_user_settings
from core.readiness import compute_readiness_and_companies
from core.reports import format_whatsapp_report, get_weekly_summary
from core.storage import today_str
from ui.components import get_storage, render_empty_state, require_user_id

storage = get_storage()
uid = require_user_id()
settings = get_user_settings(storage, uid)
tz = settings.get("timezone", "Asia/Kolkata")
today = today_str(tz)

st.title("📊 Analytics & Placement Readiness")

readiness_data = compute_readiness_and_companies(storage, uid)
weekly = get_weekly_summary(storage, uid, ref_today=today)

# Readiness Hero
r1, r2, r3, r4 = st.columns(4)
r1.metric("🎯 Placement Readiness", f"{readiness_data['readiness_score']}%")
for idx, (comp, val) in enumerate(readiness_data["company_scores"].items()):
    if idx == 0:
        r2.metric(f"🏢 {comp}", f"{val}%")
    elif idx == 1:
        r3.metric(f"🚀 {comp}", f"{val}%")
    elif idx == 2:
        r4.metric(f"⚡ {comp}", f"{val}%")

st.info(f"🔮 **Pace Prediction:** {readiness_data['prediction_msg']}")

# 1. 90-Day Consistency / Score Heatmap
st.subheader("🗓️ 90-Day Activity & Score Trend")
evals = storage.query_all(
    "SELECT eval_date, daily_score, completion_pct, status, penalty_applied FROM daily_evaluations WHERE user_id = ? ORDER BY eval_date ASC",
    (uid,),
)
if not evals:
    render_empty_state("No daily evaluation history yet", "Complete tasks or tests today; daily evaluations populate automatically.", "📅")
else:
    df_ev = pd.DataFrame(evals)
    fig_line = px.area(
        df_ev, x="eval_date", y="daily_score",
        title="Daily Score Trend (0–100)",
        markers=True, template="plotly_dark",
    )
    fig_line.update_traces(line_color="#7C3AED")
    st.plotly_chart(fig_line, use_container_width=True)

    # Heatmap matrix by week & weekday
    df_ev["dt"] = pd.to_datetime(df_ev["eval_date"])
    df_ev["week"] = df_ev["dt"].dt.isocalendar().week.astype(int)
    df_ev["dow"] = df_ev["dt"].dt.day_name().str[:3]
    fig_hm = px.density_heatmap(
        df_ev, x="week", y="dow", z="daily_score",
        title="Activity Heatmap (Score by Week & Day)",
        color_continuous_scale="Viridis", template="plotly_dark",
    )
    st.plotly_chart(fig_hm, use_container_width=True)

# 2. Subject Radar & Test Accuracy Trend
c_left, c_right = st.columns(2)
with c_left:
    st.subheader("🕸️ Subject Mastery Radar")
    subj_acc = readiness_data["subject_accuracy"]
    if not subj_acc:
        render_empty_state("No subject data yet", "Take a quiz or mock test to see your subject radar.", "🕸️")
    else:
        cats = list(subj_acc.keys())
        vals = list(subj_acc.values())
        fig_rad = go.Figure(
            data=go.Scatterpolar(r=vals + [vals[0]], theta=cats + [cats[0]], fill="toself", line_color="#0EA5E9")
        )
        fig_rad.update_layout(
            polar=dict(radialaxis=dict(visible=True, range=[0, 100])),
            template="plotly_dark", showlegend=False, height=360,
        )
        st.plotly_chart(fig_rad, use_container_width=True)

with c_right:
    st.subheader("📈 Test Accuracy Trend")
    atts = storage.query_all(
        "SELECT attempt_date, test_name, accuracy, score FROM attempts WHERE user_id = ? AND status = 'submitted' ORDER BY id ASC",
        (uid,),
    )
    if not atts:
        render_empty_state("No submitted tests yet", "Your test accuracy progression will chart here.", "📈")
    else:
        df_att = pd.DataFrame(atts)
        fig_acc = px.line(
            df_att, x="attempt_date", y="accuracy", hover_name="test_name",
            markers=True, template="plotly_dark", range_y=[0, 105],
        )
        fig_acc.update_traces(line_color="#10B981")
        st.plotly_chart(fig_acc, use_container_width=True)

# 3. Weekly Accountability Report & WhatsApp Export
st.subheader("📋 Weekly Accountability Report")
w1, w2, w3, w4 = st.columns(4)
w1.metric("XP Gained (7d)", f"+{weekly['xp_gained']}")
w2.metric("XP Lost (7d)", f"-{weekly['xp_lost']}")
w3.metric("Absents (7d)", f"{weekly['absents']}")
w4.metric("Penalties (7d)", f"{weekly['penalties']}")

wa_text = format_whatsapp_report(weekly, readiness_data["readiness_score"])
st.text_area("📲 Study Buddy Accountability Message (WhatsApp-ready)", value=wa_text, height=140)
if evals:
    st.download_button(
        "⬇️ Download Evaluations CSV",
        data=pd.DataFrame(evals).to_csv(index=False).encode("utf-8"),
        file_name="placementpro_analytics.csv",
        mime="text/csv",
    )
