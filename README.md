# PhoneScope

Used-phone checker: reads battery health and charge cycles over ADB, helps with the PTA check, and predicts a fair price with a machine-learning model.

## Run it
1. Install Android platform-tools (ADB) and Python 3.10+.
2. `pip install -r requirements.txt`
3. `python ml/train.py` (trains the price model and logs runs to MLflow)
4. `python app.py` then open http://127.0.0.1:5000
   The first run prints the admin username and password. Change it from the Password page.

## Portals
- Public: `/` scan a phone and see the report. No login.
- Admin: `/admin/login` dashboard with today's checks, search, edit, delete.

## MLflow
`mlflow ui --backend-store-uri sqlite:///mlflow.db` then open http://localhost:5000 (use `--port 5001` if the app is running).

## Notes
- PTA check: the official site uses a captcha, so the app opens it and records the result by hand.
- Cycle count and capacity depend on the phone. Some phones block them over ADB.
- data/phones.csv is synthetic until you replace it with real listings.
