"use client";

import Link from "next/link";

import { StatusBadge, Table, TBody, Td, Th, THead, Tr } from "@/components/ui";
import type { JobListItem } from "@/lib/types";

const score = (s?: number | null) => (s == null ? "–" : `${Math.round(s)}`);

export function JobTable({ jobs }: { jobs: JobListItem[] }) {
  return (
    <Table>
      <THead>
        <tr>
          <Th className="w-full">Title</Th>
          <Th>Company</Th>
          <Th>Location</Th>
          <Th>Status</Th>
          <Th className="text-right">Match</Th>
          <Th className="text-right">Rev.</Th>
          <Th>Fetched</Th>
        </tr>
      </THead>
      <TBody>
        {jobs.map((job) => (
          <Tr key={job.id}>
            <Td className="max-w-0 truncate">
              <Link href={`/jobs/${job.id}`} className="hover:underline" title={job.error ?? job.title}>
                {job.title}
              </Link>
            </Td>
            <Td className="max-w-48 truncate">{job.company}</Td>
            <Td className="max-w-40 truncate text-fg-muted">{job.location ?? ""}</Td>
            <Td>
              <StatusBadge status={job.status} />
            </Td>
            <Td className="text-right">{score(job.match_score)}</Td>
            <Td className="text-right text-fg-muted">{job.revision_count}</Td>
            <Td className="text-fg-muted">{job.fetched_on}</Td>
          </Tr>
        ))}
      </TBody>
    </Table>
  );
}
