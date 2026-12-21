import { useRecordContext, useTranslate, useNotify } from "ra-core";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { astrictRequest } from "../providers/supabase/astrictAuthProvider";
import { CreateButton } from "@/components/admin/create-button";
import { DataTable } from "@/components/admin/data-table";
import { ExportButton } from "@/components/admin/export-button";
import { List } from "@/components/admin/list";
import { SearchInput } from "@/components/admin/search-input";
import { Badge } from "@/components/ui/badge";

import { TopToolbar } from "../layout/TopToolbar";

const SalesListActions = () => (
  <TopToolbar>
    <ExportButton />
    <CreateButton label="Invite user" />
  </TopToolbar>
);

const filters = [<SearchInput source="q" alwaysOn />];

const OptionsField = (_props: { label?: string | boolean }) => {
  const record = useRecordContext();
  const translate = useTranslate();
  if (!record) return null;
  return (
    <div className="flex flex-row gap-1">
      {record.administrator && (
        <Badge
          variant="outline"
          className="border-blue-300 dark:border-blue-700"
        >
          {translate("resources.sales.fields.administrator")}
        </Badge>
      )}
      {record.disabled && (
        <Badge
          variant="outline"
          className="border-orange-300 dark:border-orange-700"
        >
          {translate("resources.sales.fields.disabled")}
        </Badge>
      )}
    </div>
  );
};

export function SalesList() {
  return (
    <List
      filters={filters}
      actions={<SalesListActions />}
      sort={{ field: "first_name", order: "ASC" }}
    >
      <PendingInvitations />
      <DataTable bulkActionButtons={false}>
        <DataTable.Col source="first_name" />
        <DataTable.Col source="last_name" />
        <DataTable.Col source="email" />
        <DataTable.Col label={false}>
          <OptionsField />
        </DataTable.Col>
      </DataTable>
    </List>
  );
}

type PendingInvitation = { email: string; invitation_id: string; administrator: boolean };

function PendingInvitations() {
  const notify = useNotify();
  const client = useQueryClient();
  const { data = [] } = useQuery({
    queryKey: ["astrict-invitations"],
    queryFn: () => astrictRequest<PendingInvitation[]>("/api/invitations"),
  });
  const cancel = useMutation({
    mutationFn: (id: string) => astrictRequest(`/api/invitations/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: ["astrict-invitations"] });
      notify("Invitation cancelled");
    },
    onError: (error) => notify(error.message, { type: "error" }),
  });
  if (!data.length) return null;
  return (
    <section className="mb-4 rounded-lg border p-4">
      <h2 className="font-semibold mb-2">Pending invitations</h2>
      {data.map((invitation) => (
        <div key={invitation.invitation_id} className="flex items-center justify-between gap-2 py-2">
          <span className="text-sm break-all">{invitation.email}{invitation.administrator ? " (Administrator)" : ""}</span>
          <Button size="sm" variant="outline" disabled={cancel.isPending} onClick={() => cancel.mutate(invitation.invitation_id)}>Cancel invitation</Button>
        </div>
      ))}
    </section>
  );
}
