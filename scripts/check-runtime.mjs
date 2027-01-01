// Run inside a web service. Return only versions and readiness, never API bodies.
import {execFileSync} from 'node:child_process';
import {readFileSync} from 'node:fs';

function version(value) {
  return typeof value === 'string' && /^\d+\.\d+\.\d+$/.test(value) ? value : null;
}

function command(program, ...args) {
  return execFileSync(program, args, {encoding: 'utf8', timeout: 12000, stdio: 'pipe'}).trim();
}

function pkg(name) {
  const path = `/usr/local/lib/node_modules/${name}/package.json`;
  return version(JSON.parse(readFileSync(path, 'utf8')).version);
}

try {
  const response = await fetch('http://127.0.0.1:3001/health', {
    redirect: 'error', signal: AbortSignal.timeout(5000),
  });
  const health = await response.json();
  const api = JSON.parse(command('chamber-attach', 'api', 'get', '/api/info'));
  console.log(JSON.stringify({
    cli: version(command('opencode2', '--version').replace(/^opencode v/, '')),
    package: pkg('@opencode/cli'),
    api: version(api.version),
    web: pkg('@openchamber/web'),
    health: version(health.openchamberVersion),
    ready: response.ok && health.isOpenCodeReady === true,
  }));
} catch {
  console.error('Unable to verify the installed packages, CLI, attached API or web health.');
  process.exitCode = 1;
}
