import type { ChannelCompany } from '../api/channel-api';

/** Explicit demo ownership must match the signed-in demo identity. Attribution is not ownership. */
export function ownedMockCompanies(identity: { account: string; role?: string } | null, value: unknown): ChannelCompany[] {
  if (!identity || identity.role === 'admin' || identity.role === 'super_admin' || !value || typeof value !== 'object') return [];
  const stored = value as { account?: unknown; group_owner?: unknown; owned_companies?: unknown };
  if (stored.account !== identity.account || stored.group_owner !== true || !Array.isArray(stored.owned_companies)) return [];
  return stored.owned_companies.filter((item): item is ChannelCompany => Boolean(
    item && typeof item.code === 'string' && typeof item.company_name === 'string' && typeof item.promotion_url === 'string' && typeof item.enabled === 'boolean',
  ));
}
