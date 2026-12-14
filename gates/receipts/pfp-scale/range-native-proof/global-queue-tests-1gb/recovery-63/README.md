# One-group recovery checkpoint

Group 63 (and the trailer/index records) was removed from a private 1 GB work
directory.  `xsa build --range-native-resume` regenerated only that group,
expanded three backend jobs, retained the mtime of group 0, and produced the
canonical 846,903,896-byte index with SHA-256
`5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`.
