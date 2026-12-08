# 🎯 PlacementPro – Student Performance Analysis & Exam Platform

A strict, gamified, 90-day campus placement preparation dashboard, Excel-powered course manager, and proctored-style locked exam platform built with Python & Streamlit.

---

## ✨ Key Features

- **Course & Content Manager**: Create, activate/pause, duplicate, reorder, and soft-delete courses (30-day Trash & 1-click Restore).
- **Excel ETL Hub (`Admin / Content Manager`)**: Upload multi-sheet `.xlsx`/`.xls`/`.csv` workbooks with column aliases, preview, SHA-256 deduplication, formula-injection & macro sanitization, row-level error Excel download, and 1-click batch rollback.
- **633+ Seed Questions (`Placement Core`)**: Covers DSA, C/C++/Java/Python, SQL, Core CS (OOP, DBMS, OS, CN, System Design), Quant Aptitude, Logical Reasoning, Verbal Ability, and Interview/Company guides.
- **Locked Exam Arena**: Server-side deadlines, server-side grading (answers never sent to browser during exam), resume after refresh, double-submit prevention, and a bidirectional HTML/JS focus-lock component (`Practice`, `Focus`, `Strict`, `Hardcore`).
- **Strict Mode & Catch-up Penalties**: Idempotent catch-up evaluation on every app open for missed days, Debt tasks, Red Alert recovery, and limited Monthly Leave Passes + Streak Freeze tokens.
- **Weak-Area Engine & Spaced Repetition**: Confidence-weighted topic classification (minimum 5 attempts), 1/3/7/14-day spaced repetition, and Mistake Notebook with Revenge Rounds.
- **Gamification & Analytics**: XP with daily caps & diminishing returns, 5 rank levels, badges, Mystery Chest, Question of the Day, Pomodoro timer, Plotly 90-day heatmap/radar/trends, Placement Readiness Score + ETA, and WhatsApp-ready Study Buddy summary.

---

## 📸 Screenshots

> _Placeholder: Add screenshots of Today Dashboard, Locked Exam Arena, Analytics Radar, and Excel Import Preview here._

---

## 📥 Excel Format Guide

Download the ready-to-use templates directly from the repo or inside the app:
- Empty template with instruction rows: [`templates/PlacementPro_Template.xlsx`](templates/PlacementPro_Template.xlsx)
- Filled example (2 topics, 20 questions, 1 test): [`templates/Sample_Course.xlsx`](templates/Sample_Course.xlsx)

| Sheet Name | Key Columns |
|---|---|
| `Courses` | `course_name`, `description`, `icon`, `target_days` |
| `Syllabus` | `course_name`, `subject`, `topic`, `subtopic`, `day_no`, `est_minutes`, `priority`, `resources_url` |
| `Questions` | `course_name`, `subject`, `topic`, `qtype` (`mcq_single`/`mcq_multi`/`numeric`/`true_false`), `difficulty` (`Easy`/`Medium`/`Hard`), `question`, `option_a`..`option_f`, `correct` (`B`, `A,C`, `42`), `explanation`, `marks`, `negative_marks`, `est_time_sec`, `tags`, `source` |
| `Tests` | `test_name`, `course_name`, `duration_min`, `total_marks`, `negative_marking` (`Y`/`N`), `shuffle_questions`, `shuffle_options`, `sections`, `instructions`, `pass_percent` |
| `Test_Questions` | `test_name`, `question_ref` (ID, hash, or exact question text), `section`, `order` |

Single-sheet mode (just a `Questions` sheet or `.csv`) is also supported!

---

## 🚀 Local Setup

```bash
git clone https://github.com/AshuKumar412/MyEvaluatorAndGuide.git
cd MyEvaluatorAndGuide
python -m venv venv
# Windows:
venv\Scripts\activate
# macOS/Linux:
# source venv/bin/activate

pip install -r requirements.txt
streamlit run app.py
```

Run the test suite & seed validator:
```bash
python scripts/validate_bank.py
pytest -v
```

---

## ☁️ Deploy on Streamlit Community Cloud

1. Push this repository to GitHub.
2. Go to [share.streamlit.io](https://share.streamlit.io) and click **New app**.
3. Select repository `AshuKumar412/MyEvaluatorAndGuide`, branch `main`, and main file `app.py`.
4. Click **Deploy** (zero extra setup required!).
5. *(Optional Remote Backup)* In **App Settings → Secrets**, add either a private GitHub Gist or Supabase config:
   ```toml
   [github_gist]
   token = "ghp_your_token"
   gist_id = "your_private_gist_id"
   ```
   *(or `[supabase]` with `url`, `key`, `table`)*.

---

## 💾 Backup Advice

Streamlit Community Cloud's local filesystem (`placementpro.db`) is **ephemeral** and resets on container restarts/redeploys.
- Use the **Download JSON Backup** button in the sidebar (reminds you every 3 days and after every Excel upload) or in **Settings**.
- Restore anytime in **Settings → Backup & Restore**.

---

## ⚠️ Known Limitations

- **Browser-based Focus Lock**: Lock Mode uses browser APIs (`fullscreenchange`, `visibilitychange`, `window.blur`, keyboard/context-menu interception). It is **not OS-level** and cannot block OS-level shortcuts like `Alt+Tab` or `Win+Tab`—though leaving the window triggers `window.blur` / `visibilitychange` violations logged on the server.
- **No Background Cron**: Daily evaluations run on-demand when you open the app.
