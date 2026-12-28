import assert from 'node:assert/strict';
import { test } from 'node:test';
import { ownedMockCompanies } from '../src/features/channel/model/mock-group-ownership.ts';
const school = { code: 'SCHOOL', company_name: 'QA School', enabled: true, promotion_url: 'https://example.invalid/login/SCHOOL' };
test('invitation and historical demo school names do not grant ownership', () => {
  assert.deepEqual(ownedMockCompanies({account:'admin-demo',role:'user'}, {account:'admin-demo', referral_code:'SCHOOL', company_name:'演示学院'}), []);
  assert.deepEqual(ownedMockCompanies({account:'ordinary',role:'user'}, {account:'ordinary', referral_code:'SCHOOL'}), []);
  assert.deepEqual(ownedMockCompanies({account:'ordinary'}, null), []);
});
test('explicit demo owner belongs only to the matching non-admin login', () => {
  const stored = {account:'school_login', group_owner:true, owned_companies:[school]};
  assert.deepEqual(ownedMockCompanies({account:'school_login',role:'user'},stored), [school]);
  assert.deepEqual(ownedMockCompanies({account:'admin-demo',role:'admin'},stored), []);
  assert.deepEqual(ownedMockCompanies({account:'another_login',role:'user'},stored), []);
});
