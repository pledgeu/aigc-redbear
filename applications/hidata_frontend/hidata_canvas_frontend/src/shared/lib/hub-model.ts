// Saved workflows keep their exact provider code for pricing and submission.
export const isHubModel = (code: unknown) =>
  typeof code === 'string' && (code.startsWith('redbearhub-') || code.startsWith('hispeed-'))

export const isHubSeedance25 = (code: unknown) =>
  code === 'redbearhub-seedance-2-5' || code === 'hispeed-seedance-2-5'
