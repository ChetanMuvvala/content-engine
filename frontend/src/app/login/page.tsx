import { redirect } from "next/navigation";
import { BrandPanel } from "@/components/auth/brand-panel";
import { LoginForm } from "@/components/auth/login-form";
import { SetupRequired } from "@/components/setup-required";
import { isSupabaseConfigured } from "@/lib/supabase/config";
import { createClient } from "@/lib/supabase/server";

export const metadata = { title: "Sign in" };
export const dynamic = "force-dynamic";

interface LoginPageProps {
  searchParams: Promise<{
    next?: string | string[];
    error?: string | string[];
  }>;
}

export default async function LoginPage({ searchParams }: LoginPageProps) {
  if (!isSupabaseConfigured()) {
    return <SetupRequired />;
  }

  const supabase = await createClient();
  const {
    data: { user },
  } = await supabase.auth.getUser();
  if (user) {
    redirect("/projects");
  }

  const params = await searchParams;
  const nextParam = Array.isArray(params.next) ? params.next[0] : params.next;
  const nextPath =
    typeof nextParam === "string" &&
    nextParam.startsWith("/") &&
    !nextParam.startsWith("//")
      ? nextParam
      : "/projects";

  const errorParam = Array.isArray(params.error) ? params.error[0] : params.error;
  const initialError =
    errorParam === "auth_callback"
      ? "That confirmation link is invalid or expired. Request a new one."
      : null;

  return (
    <main className="relative flex min-h-svh items-stretch bg-background">
      <BrandPanel />
      <section className="relative flex flex-1 items-center justify-center px-5 py-10 sm:px-8">
        <div className="ce-grid pointer-events-none absolute inset-0 opacity-30 lg:hidden" />
        <div className="pointer-events-none absolute -top-32 right-0 h-72 w-72 rounded-full bg-violet-600/10 blur-3xl lg:hidden" />
        <div className="relative w-full max-w-sm">
          <LoginForm nextPath={nextPath} initialError={initialError} />
        </div>
      </section>
    </main>
  );
}
