# Learning

* [A failed request rolls back test setup that was not committed](a-failed-request-rolls-back-test-setup-that-was-not-committed.md) - Why did rows a test created vanish after an API call that returned 409 or 404, and how should a test that expects an error response set up its data?
* [A full sweep misses healthy devices](a-full-sweep-misses-healthy-devices.md) - Why did a device that was plainly working go 20 minutes without answering a check, and why does the scanner ask missed devices a second time?
* [A port conflict can pass the health check against another app](a-port-conflict-can-pass-health-against-another-app.md) - Why did WO-0001's proof pass HEALTH and AC1 but fail everything else, and why are the dev ports 8003 and 5176?
* [API tests need a home-network client address](api-tests-need-a-home-network-client-address.md) - Why does every API test get 403, and how do tests set the client address the home-network guard checks?
* [cap_add does not reach a non-root process](cap-add-does-not-reach-a-non-root-process.md) - Why does the production monitor need a file capability on arp-scan when compose already gives it NET_RAW, and what breaks if the Dockerfile loses it?
* [created_at is the same for every row written in one transaction](created-at-is-the-same-for-every-row-in-a-transaction.md) - Why can't a test or a query order rows by created_at to get the order they were written, and what should it order by instead?
* [JSONB does not keep key order](jsonb-does-not-keep-key-order.md) - Why did a change's before and after values come back from network_activity in a different order than they were written, and how should code that lists them choose the order?
* [The monitor can start before the API has migrated](the-monitor-can-start-before-the-api-has-migrated.md) - Why did the monitor exit with "relation network_monitor_state does not exist" after a schema change, and why does its startup retry?
