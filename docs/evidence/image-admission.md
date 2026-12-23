# Which images may run: staging, 23 December 2026

Server-side dry runs of a pod in namespace `app`, which otherwise meets the Pod Security rules.

| Image | Result |
|---|---|
| Ours, by digest, signed by the build workflow | accepted |
| Ours, by tag | refused: `does not have a digest` |
| From our registry, by digest, not signed | refused: `Image is not signed by the build workflow on main` |
| From another registry, by digest | refused: `Images in namespace app must come from this project's registry` |

The unsigned image was a signature object from the same repository: a real digest that nobody signed.
