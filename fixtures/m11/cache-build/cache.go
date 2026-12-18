package main

// Module 11's release 0.5.0: "stock lookups served from an in-memory cache". The cache warmer below loads a block of
// product variants every second and never evicts anything, so the process grows by about CACHE_KB_PER_SECOND
// kilobytes a second until the container's memory limit kills it. Nothing else changes: same routes, same probes,
// same metrics, no errors, so a canary that judges errors passes it. Built by labs/m11/rca.sh images as
// northstar/inventory-api:0.5.0 from your own inventory-api source plus this file.

import (
	"os"
	"strconv"
	"time"
)

var productVariantCache [][]byte

func init() {
	kb := 160
	if v, err := strconv.Atoi(os.Getenv("CACHE_KB_PER_SECOND")); err == nil && v > 0 {
		kb = v
	}
	go func() {
		for range time.Tick(time.Second) {
			block := make([]byte, kb*1024)
			for i := range block {
				block[i] = byte(i)
			}
			productVariantCache = append(productVariantCache, block)
		}
	}()
}
