---
type: changed
bump: patch
---
`sl-compile` no longer refuses the sixth compiled agent in a project (issue #16). Past five it prints a note that each agent description is loaded in every session, about 15 to 30 tokens per agent, and still writes the file. Before, a project with more than five roles could not compile the rest.
