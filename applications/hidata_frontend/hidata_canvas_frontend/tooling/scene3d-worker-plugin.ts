import { build, type Plugin } from 'vite'
import { fileURLToPath } from 'node:url'

/** Bundle once: the opaque sandbox must never import code from the app origin. */
export const scene3dWorkerPlugin = (): Plugin => {
  let compiled: Promise<string> | undefined
  const source = () => compiled ||= (async () => {
    const result = await build({ configFile: false, publicDir: false, logLevel: 'error', plugins: [],
      build: { write: false, minify: true, target: 'es2022', lib: {
        entry: fileURLToPath(new URL('../src/features/canvas/model/scene3d-builder.worker.ts', import.meta.url)), formats: ['iife'], name: 'HiDataSceneBuilder'
      } } })
    const output = (Array.isArray(result) ? result[0] : result) as { output: { type: string; code?: string }[] }
    return output.output.find(chunk => chunk.type === 'chunk')!.code!
  })()
  return {
    name: 'hidata-scene3d-isolated-builder',
    configureServer(server) {
      server.middlewares.use('/scene3d-sandbox.html', (_req, res, next) => {
        res.setHeader('Content-Security-Policy', "sandbox allow-scripts; default-src 'none'; script-src 'self' 'unsafe-eval' blob:; worker-src blob:; connect-src 'none'; img-src 'none'; style-src 'none'; frame-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'")
        next()
      })
      server.middlewares.use('/scene3d-builder.js', async (_req, res, next) => {
        try { res.setHeader('Content-Type', 'text/javascript'); res.setHeader('Cache-Control', 'no-store'); res.end(await source()) }
        catch (error) { next(error) }
      })
      server.watcher.on('change', path => { if (/scene3d(Builder\.worker|ProgramGuard)\.ts$/.test(path)) compiled = undefined })
    },
    async generateBundle() { this.emitFile({ type: 'asset', fileName: 'scene3d-builder.js', source: await source() }) }
  }
}
