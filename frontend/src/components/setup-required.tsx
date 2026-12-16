import { CircleAlert } from "lucide-react";
import { Logo } from "@/components/brand/logo";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

const FRONTEND_ENV = `NEXT_PUBLIC_SUPABASE_URL=https://<project-ref>.supabase.co
NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=sb_publishable_...
BACKEND_URL=http://localhost:8000`;

const BACKEND_ENV = `DATABASE_URL=postgresql://postgres:<password>@<host>:5432/postgres
SUPABASE_URL=https://<project-ref>.supabase.co
SUPABASE_JWT_SECRET=<jwt secret, or leave empty to use JWKS>`;

export function SetupRequired() {
  return (
    <main className="relative flex min-h-svh items-center justify-center overflow-hidden px-5 py-12">
      <div className="ce-grid pointer-events-none absolute inset-0 opacity-60" />
      <div className="pointer-events-none absolute -top-40 left-1/2 h-[420px] w-[720px] -translate-x-1/2 rounded-full bg-violet-600/20 blur-[120px]" />

      <div className="relative w-full max-w-xl space-y-6">
        <Logo href="/" className="mx-auto w-fit" />
        <Card className="gap-0 border-0 bg-card/85 py-0 ring-1 ring-white/[0.08] backdrop-blur">
          <CardHeader className="px-6 pb-4 pt-6">
            <p className="mb-1 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-[0.16em] text-violet-300">
              <CircleAlert className="size-3.5" /> Setup required
            </p>
            <CardTitle className="text-xl font-semibold tracking-tight text-zinc-50">
              Connect Supabase to start
            </CardTitle>
            <CardDescription className="text-sm leading-relaxed">
              Sign-in and the dashboard need a Supabase project. Add the variables below, then restart
              the dev servers. No secret keys belong in <code className="text-zinc-300">NEXT_PUBLIC_*</code> variables.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-5 px-6 pb-6">
            <div>
              <p className="mb-2 text-[11px] font-semibold uppercase tracking-[0.14em] text-zinc-500">
                Frontend · <span className="normal-case tracking-normal text-zinc-400">frontend/.env.local</span>
              </p>
              <pre className="ce-scrollbar overflow-x-auto rounded-lg border border-white/[0.07] bg-black/40 py-3 pl-4 pr-2 text-xs leading-relaxed text-zinc-300">
                {FRONTEND_ENV}
              </pre>
            </div>
            <div>
              <p className="mb-2 text-[11px] font-semibold uppercase tracking-[0.14em] text-zinc-500">
                Backend · <span className="normal-case tracking-normal text-zinc-400">backend/.env</span>
              </p>
              <pre className="ce-scrollbar overflow-x-auto rounded-lg border border-white/[0.07] bg-black/40 py-3 pl-4 pr-2 text-xs leading-relaxed text-zinc-300">
                {BACKEND_ENV}
              </pre>
            </div>
            <p className="text-xs leading-relaxed text-muted-foreground">
              Apply the SQL in <code className="text-zinc-300">supabase/migrations/</code> to your Supabase
              project, then follow <code className="text-zinc-300">docs/PHASE-1.md</code> for the full setup
              and verification steps.
            </p>
          </CardContent>
        </Card>
      </div>
    </main>
  );
}
