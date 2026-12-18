# Backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload


# Worker
python -m app.worker


# Frontend
cd "C:\self-improving software engineering agent\frontend"
npm run dev