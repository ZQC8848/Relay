# Caching
Bo decided to cache splat tiles in Redis with a 15 minute TTL.
Memcached was rejected because the tiles exceed its item size limit.
