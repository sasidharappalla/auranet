<div align="center">

# 🌐 AuraNet

### A Distributed Social Platform with an Event-Driven Image Pipeline

[![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Next.js](https://img.shields.io/badge/Next.js-000000?style=for-the-badge&logo=next.js&logoColor=white)](https://nextjs.org/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?style=for-the-badge&logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![Docker](https://img.shields.io/badge/Docker-2496ED?style=for-the-badge&logo=docker&logoColor=white)](https://www.docker.com/)
[![RabbitMQ](https://img.shields.io/badge/RabbitMQ-FF6600?style=for-the-badge&logo=rabbitmq&logoColor=white)](https://www.rabbitmq.com/)
[![MinIO](https://img.shields.io/badge/MinIO-C72E49?style=for-the-badge&logo=minio&logoColor=white)](https://min.io/)
[![CI](https://github.com/sasidharappalla/auranet/actions/workflows/ci.yml/badge.svg)](https://github.com/sasidharappalla/auranet/actions/workflows/ci.yml)

<p align="center">
  <strong>39 API Operations</strong> · <strong>1,000 Concurrent Users</strong> · <strong>16 ms p95 Latency</strong> · <strong>Event-Driven Worker</strong>
</p>

---

</div>

## 🎯 What is AuraNet?

AuraNet is a full-stack social platform that combines communities, voting and threaded comments with an image-scoring pipeline. Think Reddit meets Instagram.

The platform uses an **event-driven architecture** with RabbitMQ message queues and async Python workers to process images in the background, while a time-decay hot-ranking algorithm keeps feeds fresh. The scoring step is a **mock provider** that returns random scores; `analyze_image()` in [`worker/worker.py`](worker/worker.py) is where a real vision model would plug in.

## 🏗️ Architecture

```
┌─────────────┐     ┌──────────────┐     ┌──────────────────┐
│   Next.js    │────▶│    Nginx     │────▶│   FastAPI Core   │
│  Frontend    │     │ Reverse Proxy│     │   (12 Routers)   │
└─────────────┘     └──────────────┘     └────────┬─────────┘
                                                   │
                    ┌──────────────────────────────┤
                    │                              │
              ┌─────▼──────┐              ┌───────▼────────┐
              │ PostgreSQL  │              │   RabbitMQ     │
              │  Database   │              │ Message Queue  │
              └─────────────┘              └───────┬────────┘
                                                   │
              ┌─────────────┐              ┌───────▼────────┐
              │    MinIO     │◀─────────── │  Async Python  │
              │ Object Store │              │  Image Worker  │
              └─────────────┘              └────────────────┘
```

## ✨ Key Features

### Backend & API
- **39 API operations** across 12 routers, plus a service health endpoint
- **JWT authentication** with bcrypt password hashing
- **Community system** — create, join, manage communities with role-based access
- **Nested comments** with recursive thread support
- **Substring search** across posts, communities, and users

### Content Pipeline
- **Event-driven image scoring** via RabbitMQ, with a mock scorer by default
- **Separate Python worker**, so posting an image never waits for scoring
- **Time-decay hot-ranking** in a PostgreSQL view
- **Moderation** — report button, review queue, thread locks, bans and an audit log, all limited by role

### Data & Infrastructure
- **Soft-delete patterns** preserving data integrity across the platform
- **PostgreSQL views** for computed rankings and analytics
- **MinIO object storage** for scalable image/media handling
- **Docker Compose** running the API, worker, frontend, PostgreSQL, RabbitMQ and MinIO

## 🛡️ Moderation

![The review queue, with a spam post reported three times and a rude comment](docs/moderation.png)

Anyone signed in can report a post or comment. Reports about the same thing are grouped, and the community's owner and moderators see the most reported first. They can remove it, lock the thread, or keep it. Site staff see every community and can also ban accounts. Every action goes in a log, where locks and bans can be undone.

To try it, sign up, create a community from your user menu, and report a post in it from a second account. To make an account site staff:

```bash
docker compose exec db psql -U auranet -d auranet -c "UPDATE users SET role = 'admin' WHERE username = 'you'"
```

## 🚀 Quick Start

### Prerequisites
- Docker & Docker Compose
- Node.js 20.9+ (for local frontend development)

### Run Everything

```bash
# Clone the repository
git clone https://github.com/sasidharappalla/auranet.git
cd auranet

# Create local-only credentials and replace every placeholder value
cp .env.example .env

# Start all services (after an update, run "docker compose down -v" first: it
# deletes the old data so the new schema can load)
docker compose up --build

# The app will be available at:
# Frontend:  http://localhost:3000
# API:       http://localhost:8000
# API Docs:  http://localhost:8000/docs
# RabbitMQ:  http://localhost:15672
# MinIO:     http://localhost:9003
```

## 🛠️ Tech Stack

| Layer | Technology |
|-------|-----------|
| **Frontend** | Next.js, React, TypeScript, TailwindCSS |
| **Backend** | FastAPI, Python 3.11+, Pydantic |
| **Database** | PostgreSQL 16, SQLAlchemy (async) |
| **Message Queue** | RabbitMQ with pika |
| **Object Storage** | MinIO (S3-compatible) |
| **Auth** | JWT access tokens |
| **Reverse Proxy** | Nginx |
| **Containerization** | Docker, Docker Compose |

## 📊 Performance

Measured with 1,000 users active at once (each pausing about a second between
actions) on a site with 10,000 posts, 226,000 votes and 50,000 comments. The
traffic is mostly feed reads, plus opening posts, searching, voting and commenting.

| | Before | After |
|---|---|---|
| Response time, p95 | 12.0 s | **16 ms** |
| Response time, median | 4.2 s | **5 ms** |
| Failed requests | 139 of 8,493 | **0 of 54,173** |
| Requests per second | 134 | **931** |

The first load test exposed four problems, all fixed:

- **Feed:** every page view re-counted every vote and comment on the site. The
  counts now run only for the 25 posts on the page.
- **Connections:** the four API processes could open 120 database connections, more
  than the 100 Postgres allows.
- **Votes:** people voting at the same moment could overwrite each other, leaving 16
  of 20 test posts with a wrong score. Votes on a post now take turns.
- **Comments:** building a thread compared every comment with every other one. It now
  takes a single pass.

At 2,500 users nothing failed, but p95 rose to 2.3 s, so that is past its limit.

"After" is the middle of three runs. Everything, including the load generator, ran in
one 10-CPU, 12 GB Docker VM on an Apple M5 Pro laptop, so this is a local result, not
a production one. To reproduce it on a fresh stack with [k6](https://k6.io):

```bash
docker compose -f docker-compose.prod.yml up --build -d
docker compose -f docker-compose.prod.yml exec -T db psql -U auranet -d auranet < benchmarks/seed.sql
BASE_URL=http://localhost k6 run benchmarks/load.js
```

## 📁 Project Structure

```
auranet/
├── backend/
│   ├── app/
│   │   ├── routers/          # 12 API routers
│   │   ├── services/         # MinIO and RabbitMQ integrations
│   │   ├── auth.py           # JWT auth and dependencies
│   │   ├── models.py         # SQLAlchemy models
│   │   └── schemas.py        # Pydantic schemas
│   ├── tests/
│   ├── Dockerfile
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── app/              # Next.js app router
│   │   ├── components/       # React components
│   │   └── lib/              # API client, utils
│   ├── package-lock.json
│   └── Dockerfile
├── worker/                   # RabbitMQ image-analysis consumer
├── benchmarks/              # k6 load test and its sample data
├── docs/                    # README images
├── nginx/
│   └── nginx.conf
├── .github/workflows/ci.yml
├── docker-compose.yml
└── README.md
```

## Verification

```bash
# Backend
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
ruff check app tests
pytest   # set TEST_DATABASE_URL to a Postgres loaded with init.sql to run the database tests too

# Frontend
cd ../frontend
npm ci
npm audit --omit=dev
npm run lint
npm run build
```

GitHub Actions runs the backend tests and frontend production build on every push and pull request.

## 🤝 Contributing

Contributions are welcome! Feel free to open issues or submit PRs.

## 📄 License

This project is licensed under the MIT License.

---

<div align="center">
  <p>Built with ❤️ by <a href="https://github.com/sasidharappalla">Sasidhar Appalla</a></p>
</div>
