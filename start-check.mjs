// Run locally from a reviewed checkout with GitHub CLI authenticated to github.com.
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { writeFileSync } from 'node:fs';
import { setTimeout as pause } from 'node:timers/promises';

const git = (...args) => execFileSync('git', args, { encoding: 'utf8' }).trim();
const revision = process.argv[2];
if (process.env.GITHUB_ACTIONS || !/^[a-f0-9]{40}$/.test(revision)) {
  throw Error('Run locally with an approved full source commit SHA');
}
const remote = git('remote', 'get-url', 'origin');
const match = remote.match(/^https:\/\/github\.com\/kitafrica\/(kit-attend|kit-pos-desktop|kit-remote)-release-ci\.git$/);
if (!match || git('remote', 'get-url', '--push', 'origin') !== remote ||
    git('branch', '--show-current') !== 'main' || git('status', '--porcelain')) {
  throw Error('Use a clean main checkout of the HTTPS release repository');
}
const source = 'kitafrica/' + match[1];
const repo = source + '-release-ci';
const environment = repo + '/environments/windows-check';
const expectedJobs = match[1] === 'kit-attend' ? 1 : 2;
const token = execFileSync('gh', ['auth', 'token', '--hostname', 'github.com'], {
  encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'],
}).trim();

async function request(path, method = 'GET') {
  for (let attempt = 1; attempt <= 3; attempt++) {
    const response = await fetch('https://api.github.com/repos/' + path, {
      headers: { Authorization: 'Bearer ' + token }, method, redirect: 'manual',
      signal: AbortSignal.timeout(15000),
    }).catch(() => null);
    if (response && response.status < 500) return response;
    await pause(1000 * attempt);
  }
  throw Error('GitHub API unavailable');
}

async function read(path) {
  const response = await request(path);
  if (!response.ok) throw Error('GitHub API returned ' + response.status);
  return response.json();
}

async function waitForJobs(commit, deadline) {
  let run;
  while (Date.now() < deadline && !interrupted) {
    await pause(4000);
    if (!run) {
      const result = await read(repo + '/actions/workflows/windows.yml/runs?event=push&branch=main&head_sha=' + commit);
      run = result.workflow_runs.find(item => item.head_sha === commit && item.run_attempt === 1);
      if (!run) continue;
      console.log(run.html_url);
    }
    const { jobs } = await read(repo + '/actions/runs/' + run.id + '/attempts/1/jobs');
    if (jobs.length === expectedJobs && jobs.every(job => job.status === 'completed' ||
        job.steps?.some(step => step.name === 'Check the approved revision, test and package' &&
          ['in_progress', 'completed'].includes(step.status)))) return;
  }
  if (interrupted) throw Error('Stopped waiting for the check');
  throw Error('Runner queue exceeded the download window. Retry from updated main.');
}

const [app, release, main, config, policies] = await Promise.all([
  read(source), read(repo), read(repo + '/branches/main'),
  read(environment), read(environment + '/deployment-branch-policies'),
]);
const policy = policies.branch_policies[0];
if (!app.private || release.visibility !== 'public' || main.commit.sha !== git('rev-parse', 'HEAD') ||
    !config.deployment_branch_policy?.custom_branch_policies ||
    policies.total_count !== 1 || policy.type !== 'branch' || policy.name !== 'main') {
  throw Error('Check repository visibility, main checkout and environment branch restrictions');
}
const active = await read(repo + '/actions/workflows/windows.yml/runs?branch=main&per_page=10');
if (active.workflow_runs.some(run => run.status !== 'completed')) {
  throw Error('A Windows check is already running. Wait for it to finish.');
}

const response = await request(source + '/tarball/' + revision);
if (response.status !== 302) throw Error('Approved revision unavailable');
const url = new URL(response.headers.get('location'));
if (url.origin !== 'https://codeload.github.com' || !url.search ||
    url.pathname !== '/' + source + '/legacy.tar.gz/' + revision) {
  throw Error('Unexpected archive origin');
}
const deadline = Date.now() + 255000;
const pin = createHash('sha256').update(revision).digest('hex');
writeFileSync('revision.sha256', pin + '\n# Requested ' + new Date().toISOString() + '\n');
git('commit', '-m', 'Request a Windows package check', '--only', '--', 'revision.sha256');
const commit = git('rev-parse', 'HEAD');
if (git('rev-parse', 'HEAD^') !== main.commit.sha ||
    git('diff', '--name-only', main.commit.sha, commit) !== 'revision.sha256') {
  throw Error('Unexpected changes in the check request');
}

const key = 'APPROVED_SOURCE_' + commit.toUpperCase();
const secret = environment + '/secrets/' + key;
let interrupted = false;
process.on('SIGINT', () => { interrupted = true; });
try {
  execFileSync('gh', ['secret', 'set', key, '--repo', repo, '--env', 'windows-check'], {
    env: { ...process.env, GH_HOST: 'github.com', GH_TOKEN: token },
    input: url.href, stdio: ['pipe', 'ignore', 'ignore'],
  });
  git('push', 'origin', commit + ':refs/heads/main');
  await waitForJobs(commit, deadline);
} finally {
  const removed = await request(secret, 'DELETE');
  if (![204, 404].includes(removed.status) || (await request(secret)).status !== 404) {
    throw Error('Check temporary secret cleanup in windows-check for ' + key);
  }
  console.log('Temporary download removed from windows-check.');
}
