// The Windows shell talks to the bundled POSIX backend through WSL localhost.
const { build, Platform, Arch } = require('electron-builder')
const { downloadArtifact } = require('@electron/get')
const { execFileSync } = require('node:child_process')
const { createHash } = require('node:crypto')
const fs = require('node:fs')
const path = require('node:path')

async function main() {
  const version = require('electron/package.json').version
  const checksums = require('electron/checksums.json')
  const archive = process.env.KKBOT_WIN_ELECTRON || await downloadArtifact({
    version, artifactName: 'electron', arch: 'x64', platform: 'win32', checksums,
  })
  const digest = createHash('sha256').update(fs.readFileSync(archive)).digest('hex')
  if (checksums['electron-v' + version + '-win32-x64.zip'] !== digest) throw Error('Invalid Electron archive')
  const runtime = '../build/backend.tar.gz'
  execFileSync('tar', ['-czf', runtime, '-C', '../build/electron-linux-x64', '.'],
    { env: { ...process.env, COPYFILE_DISABLE: '1' } })
  await build({
    targets: Platform.WINDOWS.createTarget(['zip'], Arch.x64),
    publish: 'never',
    config: {
      ...require('./builder.json'),
      electronDist: path.resolve(archive),
      win: { signAndEditExecutable: false, artifactName: 'kkbot-${version}-windows-x64-wsl2.zip' },
      extraResources: [
        { from: runtime, to: 'backend.tar.gz' },
        { from: '../site/logo.png', to: 'logo.png' },
      ],
      extraFiles: [{ from: 'windows.txt', to: 'README.txt' }],
    },
  })
}
main().catch(error => { console.error(error); process.exitCode = 1 })
