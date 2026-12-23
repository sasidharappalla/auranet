// Realistic traffic: each user browses, reads, searches, votes and comments,
// pausing about a second between actions. Load benchmarks/seed.sql first.
import http from "k6/http";
import { check, sleep } from "k6";

const baseUrl = __ENV.BASE_URL || "http://localhost";
const users = Number(__ENV.USERS || 1000);
const accounts = 100;

export const options = {
  scenarios: {
    traffic: {
      executor: "ramping-vus",
      stages: [
        { duration: "10s", target: users },
        { duration: "40s", target: users },
      ],
      gracefulRampDown: "5s",
    },
  },
  thresholds: {
    "http_req_duration{scenario:traffic}": ["p(95)<200"],
    "http_req_failed{scenario:traffic}": ["rate<0.01"],
    // Listed so the summary shows each action on its own line.
    ...Object.fromEntries(
      ["hot", "new", "post", "comments", "search", "communities", "vote", "comment"].map(
        (name) => [`http_req_duration{name:${name}}`, ["p(95)<200"]],
      ),
    ),
  },
};

export function setup() {
  const run = crypto.randomUUID().slice(0, 8);
  const tokens = [];
  for (let i = 0; i < accounts; i += 10) {
    const batch = [...Array(10).keys()].map((j) => {
      const name = `load_${run}_${i + j}`;
      const body = { username: name, email: `${name}@example.com`, password: crypto.randomUUID() };
      return ["POST", `${baseUrl}/api/users/register`, JSON.stringify(body), json()];
    });
    http.batch(batch).forEach((r) => tokens.push(r.json("access_token")));
  }
  const posts = http.get(`${baseUrl}/api/posts/hot?limit=1000`).json().map((p) => p.id);
  return { tokens, posts };
}

const json = (token) => ({
  headers: {
    "Content-Type": "application/json",
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
  },
});
const pick = (list) => list[Math.floor(Math.random() * list.length)];

function get(name, path) {
  const r = http.get(`${baseUrl}${path}`, { tags: { name } });
  check(r, { [`${name} ok`]: (res) => res.status === 200 });
}

function post(name, path, body, token) {
  const params = { ...json(token), tags: { name } };
  const r = http.post(`${baseUrl}${path}`, JSON.stringify(body), params);
  check(r, { [`${name} ok`]: (res) => res.status === 200 || res.status === 201 });
}

export default function ({ tokens, posts }) {
  const roll = Math.random() * 100;
  const id = pick(posts);
  if (roll < 45) get("hot", "/api/posts/hot");
  else if (roll < 55) get("new", "/api/posts/new");
  else if (roll < 75) {
    get("post", `/api/posts/${id}`);
    get("comments", `/api/posts/${id}/comments/`);
  } else if (roll < 80) get("search", `/api/search/?q=${pick(["ramen", "sunset", "desk", "user12"])}`);
  else if (roll < 85) get("communities", "/api/communities/");
  else if (roll < 95) {
    post("vote", `/api/posts/${id}/vote/`, { vote_direction: pick([1, 1, 1, -1]) }, pick(tokens));
  } else post("comment", `/api/posts/${id}/comments/`, { content: "Nice one!" }, pick(tokens));
  sleep(0.5 + Math.random());
}
