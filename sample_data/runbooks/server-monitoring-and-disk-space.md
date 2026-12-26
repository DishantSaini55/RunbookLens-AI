# Server Monitoring and Disk Space

Synthetic sample document. Owner: Infrastructure Operations.

## Monitoring stack

Prometheus scrapes every host every 30 seconds through `node_exporter` on port 9100. Alertmanager
sends critical alerts to PagerDuty and warnings to the Slack channel `#ops-alerts`. Metrics are kept
for 45 days.

## Host does not report

1. Check that the exporter answers: `curl -s http://<host>:9100/metrics | head`.
2. If there is no answer, restart it with `systemctl restart node_exporter`.
3. If the exporter answers but Prometheus shows the target as down, port 9100 is blocked. Ask the
   network team to compare the firewall rule set `fw-monitoring`.

## Disk almost full

The warning is sent at 80 percent and the critical alert at 90 percent.

1. Find the largest directories: `du -xh / --max-depth=2 | sort -h | tail -20`.
2. Rotate logs with `logrotate -f /etc/logrotate.conf`.
3. Remove unused container images: `crictl rmi --prune`.
4. If `df -h` shows a full disk but `du` does not, a deleted file is still open. Find it with
   `lsof +L1` and restart the process that holds it.
5. Never delete files under `/var/lib/postgresql`. Ask the Data Platform team to extend the volume.

## Memory pressure

An `Out of memory: Killed process` entry in `dmesg` means that the kernel stopped a process. Record
the process name, then raise the memory of the virtual machine or lower the limit of the service.
Swap is disabled on all Kubernetes nodes.

## Silence an alert

Silences need a ticket number in the comment and last at most 4 hours. Silences for critical alerts
need approval from the incident commander.
