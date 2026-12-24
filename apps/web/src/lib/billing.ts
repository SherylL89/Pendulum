export type Billing = {
  plan: { id: string; name: string; max_sources: number | null; max_members: number | null; digests: string[] };
  usage: { sources: number; members: number };
  can_upgrade: boolean;
  can_manage: boolean;
};
