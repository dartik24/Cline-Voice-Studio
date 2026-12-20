// One GPU slot per Studio worker. A slot covers a model call, never a whole
// agent turn: a parent can wait for an approval, tool or child without holding it.
export const priority = {user:0, continuation:1, child:2, compression:3, memory:4};

export class InferenceQueue {
  active = false;
  pending = [];
  memory = null;
  turns = 0;

  beginTurn() {
    this.turns++;
    this.memory?.abort();
  }

  endTurn() {
    this.turns--;
    this.pump();
  }

  acquire(rank, signal, waiting) {
    signal.throwIfAborted();
    return new Promise((resolve,reject)=>{
      const job = {rank,resolve,signal};
      job.cancel = () => {
        this.pending.splice(this.pending.indexOf(job),1);
        reject(signal.reason);
      };
      signal.addEventListener("abort",job.cancel,{once:true});
      this.pending.push(job);
      this.pending.sort((a,b)=>a.rank-b.rank);
      if (this.active) {
        waiting?.();
        if (rank<priority.memory) this.memory?.abort();
      }
      this.pump();
    });
  }

  pump() {
    if (this.active || !this.pending.length) return;
    if (this.turns && this.pending[0].rank===priority.memory) return;
    const job = this.pending.shift();
    job.signal.removeEventListener("abort",job.cancel);
    this.active = true;
    let released = false;
    job.resolve(()=>{
      if (released) return;
      released = true;
      this.active = false;
      this.pump();
    });
  }

  async summarize(signal, work) {
    // Only a private, read-only summary may be interrupted and retried.
    for (;;) {
      const release = await this.acquire(priority.memory,signal);
      const attempt = this.memory = new AbortController();
      try {
        signal.throwIfAborted();
        if (this.turns || this.pending.some(job=>job.rank<priority.memory)) continue;
        return await work(AbortSignal.any([signal,attempt.signal]));
      } catch (error) {
        if (!attempt.signal.aborted || signal.aborted) throw error;
      } finally {
        this.memory = null;
        release();
      }
    }
  }
}
