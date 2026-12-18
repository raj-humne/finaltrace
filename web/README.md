# SentinelTrace dashboard

React 18 + TypeScript + Vite + Tailwind. Talks to the FastAPI backend (`/api/v1`),
proxied to `http://localhost:8000` in development.

```bash
npm install
npm run dev               # http://localhost:5173
npm run build             # tsc -b && vite build
npm run lint              # oxlint
npm run generate:types    # regenerate src/lib/api/types.gen.ts from the running API
```

Layout: `src/pages` (routes), `src/components/shared` (domain components),
`src/components/ui` (primitives), `src/hooks` (data hooks, TanStack Query),
`src/lib` (API client, design tokens). API types are generated, never hand-written.
