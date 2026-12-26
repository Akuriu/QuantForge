// Fixed receipt-time policy. No filters on price, liquidity or future activity.
import '../apps/dashboard/launches.js';
const valid = globalThis.QFLaunches.valid;
export const bucketMs = 300_000;
const duration = 7_200_000, spacing = 120_000;
export class Cohort {
    constructor(state = {}) {
        this.pinned = new Map(state.pinned || []);
        this.next = state.next || 0;
        this.bucket = state.bucket ?? null;
        this.points = new Map(state.points || []);
        this.early = state.early || [];
        this.misses = state.misses || 0;
        this.drops = state.drops || 0;
    }
    snapshot() {
        return {pinned:[...this.pinned], next:this.next, bucket:this.bucket,
            points:[...this.points], early:this.early, misses:this.misses, drops:this.drops};
    }
    prune(t) {
        for(const [mint, start] of this.pinned) {
            if(t - start >= duration) this.pinned.delete(mint);
        }
    }
    admit(mint, t) {
        if(!valid(mint) || t < this.next || this.pinned.has(mint))return;
        this.prune(t);
        if(this.pinned.size >= 60)return;
        this.pinned.set(mint, t);
        this.next = t + spacing;
    }
    requests(t, targets) {
        this.prune(t);
        const selected = [...this.pinned.keys()].slice(0, 10);
        for(const mint of selected) {
            const start = this.pinned.get(mint);
            this.pinned.delete(mint);
            this.pinned.set(mint, start);
        }
        // Reuse the same HTTP call for the first two minutes and outcome window.
        for(const [mint, start] of this.pinned) {
            const age = t - start;
            if((age < 120000 || (age >= 680000 && age < 720000)) &&
                !selected.includes(mint) && selected.length < 30)selected.push(mint);
        }
        // Rotate the general sample too, even when an ID is already pinned.
        for(const mint of [...targets.keys()]) {
            if(selected.length >= 30)break;
            const start = targets.get(mint);
            targets.delete(mint);
            targets.set(mint, start);
            if(!this.pinned.has(mint))selected.push(mint);
        }
        return selected;
    }
    collect(t, rows, failed, dropped) {
        const bucket = Math.floor(t / bucketMs) * bucketMs;
        let completed = null;
        if(this.bucket !== null && bucket < this.bucket)throw Error('Recorder clock reversal');
        if(this.bucket !== null && this.bucket !== bucket) {
            completed = {schema:'qf-cohort/1', start:this.bucket, end:this.bucket + bucketMs,
                failedRounds:this.misses, droppedEvents:this.drops, early:this.early, points:[...this.points.values()]};
            this.points.clear();
            this.early = [];
            this.misses = this.drops = 0;
        }
        this.bucket = bucket;
        this.drops += dropped;
        if(failed)this.misses++;
        for(const [mint, admitted] of this.pinned) {
            if(!this.points.has(mint))this.points.set(mint, {mint, admitted, received:null,
                pool:null, priceUsd:null, liquidityUsd:null, volume5m:null});
        }
        for(const row of rows) {
            if(!this.pinned.has(row.mint))continue;
            const point = {...row, admitted:this.pinned.get(row.mint),received:t};
            this.points.set(row.mint,point);
            const age = t - point.admitted;
            if(age >= 0 && (age <= 120000 || (age >= 690000 && age <= 720000))) {
                if(this.early.length < 256)this.early.push(point);
                else this.drops++;
            }
        }
        return completed;
    }
}
export function backoff(value, now) {
    const until = /^\d+$/.test(value || '') ? now + 1000 * Number(value) : Date.parse(value || '');
    return Math.max(now + 60000, Number.isSafeInteger(until) ? until : 0);
}
