"""General-purpose resolvers shared by installed Mihomo configurations."""

DEFAULT_NAMESERVERS = (
    'https://dns.alidns.com/dns-query',
    'https://doh.pub/dns-query',
    'https://cloudflare-dns.com/dns-query',
    'https://dns.google/dns-query',
    '172.16.213.102',
)

# Only known, credential-free resolver addresses may enter the static dashboard.
DISPLAYABLE_NAMESERVERS = frozenset(DEFAULT_NAMESERVERS) | {
    '223.5.5.5', '223.6.6.6', '119.29.29.29', '1.1.1.1', '1.0.0.1', '8.8.8.8', '8.8.4.4',
}


def add_default_nameservers(dns):
    # Campus DNS participates in the same pool even away from campus. No domain
    # policy, network detection or fallback-only restriction is applied to it.
    dns['nameserver'] = list(dict.fromkeys([*dns.get('nameserver', []), *DEFAULT_NAMESERVERS]))
