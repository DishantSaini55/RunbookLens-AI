# High CPU Utilization

Synthetic sample document. Applies to Linux virtual machines and Kubernetes nodes.
Owner: Infrastructure Operations.

## Alert thresholds

- Warning: CPU above 80 percent for 10 minutes.
- Critical: CPU above 95 percent for 5 minutes. This pages the on-call engineer.

## Identify the process

1. Run `top -o %CPU` and note the process ID of the top consumer.
2. Look at the load average with `uptime`. A load above twice the number of cores means that work is
   queueing.
3. For a Java process, take three thread dumps, 10 seconds apart, with `jstack <pid>`. Threads that
   are busy in all three dumps are the likely cause.
4. Check `%st` (steal time) in `top`. Steal above 10 percent means that the hypervisor is
   overcommitted, and the virtual machine must be moved to another host.

## Known causes

- The nightly report job on `batch-02` runs from 01:00 to 03:00 and uses all cores. This is
  expected. Do not stop it.
- Garbage collection loops: the Java heap is almost full. `jstat -gcutil <pid>` shows the old
  generation above 95 percent.
- A runaway log shipper. Fluent Bit versions before 2.1.8 have a bug that uses a full core when the
  output is unreachable.

## Mitigation

1. For a garbage collection loop, restart the service and raise the heap (`-Xmx`) by 1 GB at most.
2. For Fluent Bit, upgrade to version 2.1.8 or later.
3. For a real increase in load, add nodes. The cluster autoscaler adds a node when pods are pending
   for 60 seconds.
4. Do not use `kill -9` on database processes. It forces crash recovery at the next start.
