// Use the Linux Electron archive and Linux wheels even when building from macOS.
const { build, Platform, Arch } = require('electron-builder')
const { downloadArtifact } = require('@electron/get')

async function main() {
  const electronDist = await downloadArtifact({
    version: require('electron/package.json').version,
    artifactName: 'electron', arch: 'x64', platform: 'linux',
    mirrorOptions: process.env.KKBOT_ELECTRON_MIRROR ? { mirror: process.env.KKBOT_ELECTRON_MIRROR, customDir: require('electron/package.json').version } : undefined,
    checksums: require('electron/checksums.json')
  })
  await build({
    targets: Platform.LINUX.createTarget(['deb', 'AppImage'], Arch.x64),
    publish: 'never',
    config: {
      ...require('./builder.json'),
      electronDist,
      extraResources: [
        { from: '../build/electron-linux-x64', to: 'runtime' },
        { from: '../site/logo.png', to: 'logo.png' }
      ]
    }
  })
}
main().catch(error => { console.error(error); process.exitCode = 1 })
