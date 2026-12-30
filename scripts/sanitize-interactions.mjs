#!/usr/bin/env node
// Compatibility entry: all public exports use the same field allowlist.
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
const args=process.argv.slice(2);
if(args.length!==2)throw Error('usage: sanitize-interactions.mjs INPUT.jsonl OUTPUT.jsonl');
const result=spawnSync(process.env.PYTHON||'python3',[fileURLToPath(new URL('./export-safe-sample.py',import.meta.url)),...args],{stdio:'inherit'});
if(result.error)throw result.error;
process.exit(result.status??1);
