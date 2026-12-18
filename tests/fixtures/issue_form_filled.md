### Is there an existing issue for this?

- [X] I have searched the existing issues

### Current Behavior

Saving a project with a non-ASCII file name crashes the CLI.

### Expected Behavior

The project is saved and the file name is kept.

### Steps To Reproduce

1. Create a file named `résumé.txt` in an empty project
2. Run `tool save .`
3. The command exits with the traceback below

### Environment

- OS: Ubuntu 22.04
- Node: 20.11.1
- npm: 10.2.4

### Relevant log output

```shell
Error: EILSEQ: illegal byte sequence, open 'résumé.txt'
    at Object.openSync (node:fs:596:3)
```

### Anything else?

_No response_
