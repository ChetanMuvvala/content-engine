"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { ChevronDown, LogOut } from "lucide-react";
import { toast } from "sonner";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { createClient } from "@/lib/supabase/client";

function initialsFromEmail(email: string | null): string {
  if (!email) return "U";
  const localPart = email.split("@")[0] ?? "U";
  const parts = localPart.split(/[._-]/).filter(Boolean);
  if (parts.length > 1 && parts[0][0] && parts[1][0]) {
    return `${parts[0][0]}${parts[1][0]}`.toUpperCase();
  }
  return localPart.slice(0, 2).toUpperCase();
}

export function UserMenu({ email }: { email: string | null }) {
  const router = useRouter();
  const [signingOut, setSigningOut] = useState(false);

  async function handleSignOut() {
    setSigningOut(true);
    try {
      const supabase = createClient();
      const { error } = await supabase.auth.signOut();
      if (error) {
        toast.error(error.message);
        setSigningOut(false);
        return;
      }
      router.replace("/login");
      router.refresh();
    } catch {
      toast.error("Could not sign out. Try again.");
      setSigningOut(false);
    }
  }

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          variant="ghost"
          className="h-9 gap-2 px-1.5 text-zinc-300 hover:bg-white/[0.05] hover:text-zinc-100"
          aria-label="Account menu"
        >
          <Avatar size="sm" className="size-7">
            <AvatarFallback className="bg-violet-500/15 text-[10px] font-semibold text-violet-200">
              {initialsFromEmail(email)}
            </AvatarFallback>
          </Avatar>
          <span className="hidden max-w-[160px] truncate text-sm lg:inline">
            {email ?? "Account"}
          </span>
          <ChevronDown className="size-3.5 text-zinc-500" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-60">
        <DropdownMenuLabel className="font-normal">
          <span className="block text-[11px] uppercase tracking-[0.12em] text-zinc-500">
            Signed in as
          </span>
          <span className="mt-0.5 block truncate text-sm text-zinc-200">
            {email ?? "Unknown user"}
          </span>
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        <DropdownMenuItem
          variant="destructive"
          disabled={signingOut}
          onSelect={(event) => {
            event.preventDefault();
            void handleSignOut();
          }}
        >
          <LogOut className="size-4" />
          {signingOut ? "Signing out…" : "Sign out"}
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
