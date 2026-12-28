import { existsSync } from 'node:fs'
import { registerHooks } from 'node:module'
import { fileURLToPath } from 'node:url'

/**
 * Lets node:test import application modules that use Vite-style
 * extensionless relative imports, and replaces selected modules
 * (network/auth/storage boundaries) with test doubles.
 *
 * `stubs` maps a source path suffix such as "/services/auth" to the URL of
 * a replacement module (usually a data: URL).
 */
export const registerSourceHooks = (stubs: Record<string, string> = {}) => registerHooks({
  resolve(specifier, context, nextResolve) {
    const parent = context.parentURL || ''
    const fromSource = parent.startsWith('file:') && parent.includes('/src/')
    if (fromSource && specifier.startsWith('.')) {
      const base = new URL(specifier, parent)
      const target = fileURLToPath(base).replace(/\.ts$/, '')
      const stub = Object.entries(stubs).find(([suffix]) => target.endsWith(suffix))
      if (stub) return { url: stub[1], shortCircuit: true }
      if (!/\.[a-z]+$/i.test(base.pathname)) {
        for (const candidate of [`${base.href}.ts`, `${base.href}/index.ts`]) {
          if (existsSync(fileURLToPath(candidate))) return { url: candidate, shortCircuit: true }
        }
      }
    }
    return nextResolve(specifier, context)
  }
})
