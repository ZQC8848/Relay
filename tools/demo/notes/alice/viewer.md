# Viewer
Alice owns the web viewer and moved it from WebGL to WebGPU in the December sprint.
The viewer requests splat tiles in batches of 64 to stay under the frame budget.
