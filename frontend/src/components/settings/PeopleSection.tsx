"use client";

import { useState } from "react";

import { Button, cn, Dialog, Spinner, Table, TBody, Td, Th, THead, Tr, useToast } from "@/components/ui";
import { useInviteUser, useMe, useRemoveUser, useUsers } from "@/lib/queries";
import type { User } from "@/lib/types";

import { inputCls, Section } from "./form";

const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

const day = (iso: string | null) =>
  iso ? new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "Never";

/**
 * Who may sign in (admins only). A row in `users` is the invite: POST /auth/users adds one,
 * DELETE /auth/users/{id} removes the person and everything of theirs.
 */
export function PeopleSection() {
  const users = useUsers();
  const me = useMe();
  const [removing, setRemoving] = useState<User | null>(null);
  return (
    <Section
      title="People"
      intro={
        <>
          Invite someone by the email of their Google account. They use Apta&apos;s Groq key, so they don&apos;t need
          their own. While the Google sign-in screen is in Testing mode, also add the same email under Google Cloud
          Console → Google Auth Platform → Audience → Test users, or Google turns them away.
        </>
      }
    >
      <InviteForm />
      <div className="py-3">
        {users.isPending ? (
          <p className="text-xs text-fg-muted">
            <Spinner className="mr-1.5" />
            Loading…
          </p>
        ) : users.isError ? (
          <p className="text-xs text-danger">Couldn&apos;t load: {users.error.message}</p>
        ) : (
          <Table data-testid="people">
            <THead>
              <Tr>
                <Th>Email</Th>
                <Th>Name</Th>
                <Th>Invited</Th>
                <Th>Last sign-in</Th>
                <Th>
                  <span className="sr-only">Actions</span>
                </Th>
              </Tr>
            </THead>
            <TBody>
              {users.data.map((u) => {
                const self = u.id === me.data?.id;
                return (
                  <Tr key={u.id} data-email={u.email}>
                    <Td>
                      {u.email}
                      {u.is_admin && <span className="ml-1.5 text-xs text-fg-muted">admin</span>}
                      {self && <span className="ml-1.5 text-xs text-fg-muted">(you)</span>}
                    </Td>
                    <Td className="text-fg-muted">{u.name ?? "—"}</Td>
                    <Td className="whitespace-nowrap text-fg-muted">{day(u.created_at)}</Td>
                    <Td className={cn("whitespace-nowrap", u.last_login_at ? "text-fg-muted" : "text-warn")}>
                      {u.last_login_at ? day(u.last_login_at) : "Not yet"}
                    </Td>
                    <Td className="text-right">
                      {!self && (
                        <Button size="sm" variant="ghost" onClick={() => setRemoving(u)}>
                          Remove
                        </Button>
                      )}
                    </Td>
                  </Tr>
                );
              })}
            </TBody>
          </Table>
        )}
      </div>
      <RemoveDialog user={removing} onClose={() => setRemoving(null)} />
    </Section>
  );
}

function InviteForm() {
  const invite = useInviteUser();
  const toast = useToast();
  const [email, setEmail] = useState("");
  const clean = email.trim().toLowerCase();
  return (
    <div className="space-y-2 py-3">
      <form
        className="flex flex-wrap items-center gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          invite.mutate(clean, {
            onSuccess: (u) => {
              setEmail("");
              toast(`Invited ${u.email}`, "ok");
            },
          });
        }}
      >
        <label className="sr-only" htmlFor="invite-email">
          Google account email
        </label>
        <input
          id="invite-email"
          type="email"
          autoComplete="off"
          placeholder="their.name@gmail.com"
          className={cn(inputCls, "w-80")}
          value={email}
          onChange={(e) => {
            setEmail(e.target.value);
            if (invite.isError) invite.reset();
          }}
        />
        <Button size="sm" type="submit" disabled={!EMAIL.test(clean) || invite.isPending}>
          {invite.isPending && <Spinner className="mr-1" />}
          Invite
        </Button>
      </form>
      {invite.isError && (
        <p className="text-xs text-danger">
          {invite.error.message === "Already invited" ? `${clean} is already invited.` : invite.error.message}
        </p>
      )}
    </div>
  );
}

/** Removing deletes everything of theirs, so it asks for their email typed out. */
function RemoveDialog({ user, onClose }: { user: User | null; onClose: () => void }) {
  const remove = useRemoveUser();
  const toast = useToast();
  const [typed, setTyped] = useState("");
  const close = () => {
    setTyped("");
    remove.reset();
    onClose();
  };
  const ok = !!user && typed.trim().toLowerCase() === user.email;
  return (
    <Dialog open={!!user} onClose={close} title={user ? `Remove ${user.email}?` : "Remove"}>
      {user && (
        <form
          className="space-y-3 text-xs"
          onSubmit={(e) => {
            e.preventDefault();
            if (!ok) return;
            remove.mutate(user.id, {
              onSuccess: () => {
                toast(`Removed ${user.email}`, "ok");
                close();
              },
            });
          }}
        >
          <p>
            They are signed out at once, and their CV, jobs, drafts, applications, settings, saved keys and PDFs are
            deleted. This can&apos;t be undone. You can invite them again later, but they start from nothing.
          </p>
          <label className="block space-y-1">
            <span>Type their email to confirm</span>
            <input
              data-autofocus
              autoComplete="off"
              className={cn(inputCls, "w-full")}
              value={typed}
              onChange={(e) => setTyped(e.target.value)}
            />
          </label>
          {remove.isError && <p className="text-danger">{remove.error.message}</p>}
          <div className="flex justify-end gap-2">
            <Button size="sm" variant="ghost" onClick={close}>
              Cancel
            </Button>
            <Button size="sm" variant="danger" type="submit" disabled={!ok || remove.isPending}>
              {remove.isPending && <Spinner className="mr-1" />}
              Remove and delete their data
            </Button>
          </div>
        </form>
      )}
    </Dialog>
  );
}
