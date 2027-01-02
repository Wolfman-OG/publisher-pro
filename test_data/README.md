# Test data

`make_sample_company.py` creates a separate company, **Sample - Blue Mountain Hardware Ltd**, with made-up
activity for 2026. Your other companies are not changed.

On the computer where Publisher Pro is installed:

```bash
python3 make_sample_company.py
```

It asks for the `admin` password (`--username` picks another administrator). When it finishes, log out and choose
the sample company on the login window.

It also adds three logins to the sample company: `maria` (accountant), `john` (sales clerk) and `auditor`
(viewer), all with the password `Sample-Pass-2026`. This password is public, so use the sample company for
testing only.
