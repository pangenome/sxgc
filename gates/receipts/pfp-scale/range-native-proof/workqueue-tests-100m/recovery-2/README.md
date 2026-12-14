# 100 MB partial-group recovery

Group 2's record and artifacts were removed from a valid 100 MB journal. Only
group 2 was re-executed (`expanded_jobs=21`, the jobs it owns/touches); valid
groups kept their artifacts and mtimes. The rebuilt container is the exact
canonical 100 MB index
`ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`.
