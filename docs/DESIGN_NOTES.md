# Talent Market Scout design notes

## Part 1

The brief leaves HTTP and data contracts to the implementation. The scaffold uses comma-separated CORS origins and resolves relative data paths from the repository root. Search queries carry keywords and an optional location override, with country and dates shared by the plan. Statistics use fractions from 0 to 1, and unavailable pay values use null. Credentials are validated by explicit methods when live clients need them. The event schema validates individual messages. The Part 7 publisher owns sequence numbers and nondecreasing progress across a run.
