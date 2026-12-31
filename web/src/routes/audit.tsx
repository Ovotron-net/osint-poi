import { keepPreviousData, useQuery } from "@tanstack/react-query"
import { createFileRoute, useNavigate } from "@tanstack/react-router"
import type { FormEvent } from "react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import {
  ApiError,
  fetchAuditActions,
  fetchAuditEvents,
  hasPermission,
  meQuery,
  Permission,
  type AuditEvent,
} from "@/lib/api"
import {
  isoToLocalInput,
  localInputToIso,
  parseAuditSearch,
  type AuditSearch,
} from "@/lib/audit-search"

const PAGE_SIZE = 50

/** The audit log for the Auditor/DPO (SEC-01, SEC-05). */
export const Route = createFileRoute("/audit")({
  validateSearch: parseAuditSearch,
  component: AuditPage,
})

function AuditPage() {
  const { auth, config, user } = Route.useRouteContext()
  // The root layout renders pages only for a signed-in user.
  const me = useQuery(meQuery(config.apiBaseUrl, auth, user!.subject))

  if (me.isPending) {
    return <p className="text-muted-foreground">Loading…</p>
  }
  if (me.isError) {
    return <p role="alert">Could not check your permissions.</p>
  }
  // The API enforces this too; the page only avoids asking when it would be refused.
  if (!hasPermission(me.data, Permission.AUDIT_READ)) {
    return <p>The audit log is for the Auditor/DPO role.</p>
  }
  return <AuditLog />
}

function AuditLog() {
  const { auth, config } = Route.useRouteContext()
  const search = Route.useSearch()
  const navigate = useNavigate({ from: Route.fullPath })

  // Every fetch writes an audit event server-side, so the page reads only when
  // the filters change or the user asks, never on focus or a timer.
  // `auth` only supplies the token; see meQuery.
  // eslint-disable-next-line @tanstack/query/exhaustive-deps
  const events = useQuery({
    queryKey: ["audit-events", config.apiBaseUrl, search],
    queryFn: ({ signal }) =>
      fetchAuditEvents(config.apiBaseUrl, auth, search, PAGE_SIZE, signal),
    staleTime: 0,
    refetchOnReconnect: false,
    retry: false,
    refetchOnWindowFocus: false,
    placeholderData: keepPreviousData,
  })
  // eslint-disable-next-line @tanstack/query/exhaustive-deps
  const actions = useQuery({
    queryKey: ["audit-actions", config.apiBaseUrl],
    queryFn: ({ signal }) => fetchAuditActions(config.apiBaseUrl, auth, signal),
    staleTime: Infinity,
  })

  const isStale = events.isPlaceholderData || events.isFetching

  // A new filter starts again from the newest page.
  const filterBy = (filters: Omit<AuditSearch, "before_seq">) =>
    void navigate({ search: filters })
  const addFilter = (filter: Omit<AuditSearch, "before_seq">) => {
    const { before_seq: _, ...current } = search
    filterBy({ ...current, ...filter })
  }

  return (
    <section className="flex w-full max-w-6xl flex-col gap-4">
      <h1 className="text-xl font-semibold">Audit log</h1>
      <AuditFilters
        // Remount when the URL changes, so the fields show what is applied.
        key={JSON.stringify(search)}
        search={search}
        actions={actions.data ?? []}
        onApply={filterBy}
        onClear={() => filterBy({})}
      />
      {events.isError ? (
        <div className="flex flex-col gap-2">
          <p role="alert">{errorMessage(events.error)}</p>
          <Button
            variant="ghost"
            size="sm"
            disabled={events.isFetching}
            onClick={() => void events.refetch()}
          >
            Refresh
          </Button>
        </div>
      ) : events.data === undefined ? (
        <p className="text-muted-foreground">Loading…</p>
      ) : (
        <>
          {/* While a read runs, the rows shown are the previous filters' or a
              cached page's. They stay visible but dimmed, so they are never
              mistaken for the new results. */}
          <div
            aria-busy={isStale}
            className={isStale ? "opacity-50" : undefined}
          >
            <EventTable events={events.data.events} onFilter={addFilter} />
          </div>
          <div className="flex items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              disabled={search.before_seq === undefined}
              onClick={() => addFilter({})}
            >
              Newest
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={
                events.isPlaceholderData || events.data.next_before_seq === null
              }
              onClick={() =>
                void navigate({
                  search: {
                    ...search,
                    before_seq: events.data.next_before_seq ?? undefined,
                  },
                })
              }
            >
              Older
            </Button>
            <Button
              variant="ghost"
              size="sm"
              disabled={events.isFetching}
              onClick={() => void events.refetch()}
            >
              Refresh
            </Button>
          </div>
        </>
      )}
    </section>
  )
}

function errorMessage(error: Error): string {
  if (error instanceof ApiError && error.status === 422) {
    return "The API rejected these filters. Check the case ID and the time range."
  }
  if (error instanceof ApiError && error.status === 503) {
    return "The audit log is unavailable. Try again shortly."
  }
  return `Could not load the audit log: ${error.message}`
}

function AuditFilters({
  search,
  actions,
  onApply,
  onClear,
}: {
  search: AuditSearch
  actions: string[]
  onApply: (filters: Omit<AuditSearch, "before_seq">) => void
  onClear: () => void
}) {
  // Keep an applied action selectable before the list loads.
  const actionOptions = Array.from(new Set(actions))
  if (search.action !== undefined && !actionOptions.includes(search.action)) {
    actionOptions.push(search.action)
  }
  actionOptions.sort()

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const text = (name: string) => {
      const value = String(form.get(name) ?? "").trim()
      return value === "" ? undefined : value
    }
    const filters: Omit<AuditSearch, "before_seq"> = {
      actor_id: text("actor_id"),
      case_id: text("case_id"),
      action: text("action"),
      occurred_from:
        (text("occurred_from") ?? "") === isoToLocalInput(search.occurred_from)
          ? search.occurred_from
          : localInputToIso(text("occurred_from") ?? ""),
      occurred_to:
        (text("occurred_to") ?? "") === isoToLocalInput(search.occurred_to)
          ? search.occurred_to
          : localInputToIso(text("occurred_to") ?? ""),
    }
    onApply(
      Object.fromEntries(
        Object.entries(filters).filter(([, value]) => value !== undefined)
      )
    )
  }

  return (
    <form
      onSubmit={submit}
      className="grid grid-cols-1 items-end gap-3 sm:grid-cols-3 lg:grid-cols-6"
    >
      <Field label="Actor" htmlFor="audit-actor">
        <Input
          id="audit-actor"
          name="actor_id"
          placeholder="Subject ID"
          defaultValue={search.actor_id}
        />
      </Field>
      <Field label="Case ID" htmlFor="audit-case">
        <Input
          id="audit-case"
          name="case_id"
          placeholder="UUID"
          defaultValue={search.case_id}
        />
      </Field>
      <Field label="Action" htmlFor="audit-action">
        <NativeSelect
          id="audit-action"
          name="action"
          className="w-full"
          defaultValue={search.action ?? ""}
        >
          <NativeSelectOption value="">Any</NativeSelectOption>
          {actionOptions.map((action) => (
            <NativeSelectOption key={action} value={action}>
              {action}
            </NativeSelectOption>
          ))}
        </NativeSelect>
      </Field>
      <Field label="From" htmlFor="audit-from">
        <Input
          id="audit-from"
          name="occurred_from"
          type="datetime-local"
          defaultValue={isoToLocalInput(search.occurred_from)}
        />
      </Field>
      <Field label="To" htmlFor="audit-to">
        <Input
          id="audit-to"
          name="occurred_to"
          type="datetime-local"
          defaultValue={isoToLocalInput(search.occurred_to)}
        />
      </Field>
      <div className="flex gap-2">
        <Button type="submit">Apply</Button>
        <Button type="button" variant="outline" onClick={onClear}>
          Clear
        </Button>
      </div>
    </form>
  )
}

function Field({
  label,
  htmlFor,
  children,
}: {
  label: string
  htmlFor: string
  children: React.ReactNode
}) {
  return (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor={htmlFor}>{label}</Label>
      {children}
    </div>
  )
}

function EventTable({
  events,
  onFilter,
}: {
  events: AuditEvent[]
  onFilter: (filter: Omit<AuditSearch, "before_seq">) => void
}) {
  if (events.length === 0) {
    return <p className="text-muted-foreground">No events match.</p>
  }
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>#</TableHead>
          <TableHead>Time</TableHead>
          <TableHead>Actor</TableHead>
          <TableHead>Action</TableHead>
          <TableHead>Case</TableHead>
          <TableHead>IP address</TableHead>
          <TableHead>Details</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {events.map((event) => (
          <TableRow key={event.seq} className="align-top">
            <TableCell className="text-muted-foreground">{event.seq}</TableCell>
            <TableCell>
              <time dateTime={event.occurred_at} title={event.occurred_at}>
                {new Date(event.occurred_at).toLocaleString()}
              </time>
            </TableCell>
            <TableCell>
              <FilterLink
                onClick={() => onFilter({ actor_id: event.actor_id })}
              >
                {event.actor_id}
              </FilterLink>
            </TableCell>
            <TableCell>{event.action}</TableCell>
            <TableCell>
              {event.case_id && (
                <FilterLink
                  onClick={() =>
                    onFilter({ case_id: event.case_id ?? undefined })
                  }
                >
                  {event.case_id}
                </FilterLink>
              )}
            </TableCell>
            <TableCell>{event.ip_address}</TableCell>
            <TableCell>
              {Object.keys(event.details).length > 0 && (
                <pre className="text-xs whitespace-pre-wrap">
                  {JSON.stringify(event.details, null, 2)}
                </pre>
              )}
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

function FilterLink({
  onClick,
  children,
}: {
  onClick: () => void
  children: React.ReactNode
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      title="Show only these events"
      className="font-mono text-xs underline-offset-2 hover:underline"
    >
      {children}
    </button>
  )
}
