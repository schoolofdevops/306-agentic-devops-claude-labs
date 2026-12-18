# The canary for canary.yml

Decision: stop

- web1 passed both of the playbook's checks (canary-run.txt), but from outside the host it is out of service: the
  load balancer marks it DOWN with L4CON, a refused connection (lb-stats.csv), and the health record shows web1 000
  since the change (status.txt).
- Why the checks passed: the change makes nginx listen on 127.0.0.1 only. The host check asks 127.0.0.1, so it
  passes; the check through the load balancer passes because web2 and web3 still serve.
- Going on would take web2 and web3 out the same way: the storefront would have no host.
- Next: roll back the listen line on web1; rewrite the change to listen on the address the load balancer reaches.
