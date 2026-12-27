#!/bin/bash
# tests/immudb_identifier.sh, in a folder with the program immudb: what is on a new immudb server's disk when the power goes 10 seconds
# after its first start? It needs sudo for the mounts, and neither virtax nor blackout.
truncate -s 1G disk.img && mkfs.ext4 -q disk.img && mkdir -p disk cut
sudo mount -o loop disk.img disk && sudo chown "$USER" disk
./immudb --dir disk/data > first.log 2>&1 &
sleep 10; kill -STOP $!
cp --sparse=always disk.img cut.img            # the disk as a power cut leaves it: what immudb had flushed or Linux had written out
kill -9 $!; sleep 1; sudo umount disk
sudo mount -o loop cut.img cut
stat -c '%s bytes %n' cut/data/immudb.identifier
./immudb --dir cut/data 2>&1 | grep ERROR
sudo umount cut
