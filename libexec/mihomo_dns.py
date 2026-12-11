"""General-purpose resolvers shared by installed Mihomo configurations."""

DEFAULT_NAMESERVERS = (
    'https://dns.alidns.com/dns-query',
    'https://doh.pub/dns-query',
    'https://cloudflare-dns.com/dns-query',
    'https://dns.google/dns-query',
)

# Only known, credential-free resolver addresses may enter the static dashboard.
DISPLAYABLE_NAMESERVERS = frozenset(DEFAULT_NAMESERVERS) | {
    '223.5.5.5', '223.6.6.6', '119.29.29.29', '1.1.1.1', '1.0.0.1', '8.8.8.8', '8.8.4.4',
    '172.16.213.102',  # Display legacy configurations without making this a default.
}


def add_default_nameservers(dns):
    # A private campus resolver must not race public resolvers for every domain.
    # Retain scoped nameserver-policy entries for private names instead.
    existing = dns.get('nameserver') or []
    if isinstance(existing, str):
        existing = [existing]
    dns['nameserver'] = list(dict.fromkeys(
        [server for server in existing if server not in ('172.16.213.102', '172.16.213.103')]
        + list(DEFAULT_NAMESERVERS)))


def repair_network_settings(config):
    """Keep routes/selections, but resolve intercepted TLS by its sniffed name.

    System DNS can bypass a TUN via an excluded LAN resolver. Sniffing only for
    rule selection still sends the poisoned destination IP to the proxy server.
    """
    if not config.get('proxies') and not config.get('proxy-providers'):
        return  # Do not activate DNS/sniffing in subscription-free standby.
    sniffer = config.setdefault('sniffer', {})
    sniffer.update(enable=True, **{'force-dns-mapping': True, 'parse-pure-ip': True,
                                  'override-destination': True})
    protocols = sniffer.setdefault('sniff', {})
    for protocol, ports in (('HTTP', [80, '8080-8880']), ('TLS', [443, 8443]), ('QUIC', [443, 8443])):
        entry = protocols.setdefault(protocol, {'ports': ports})
        entry['override-destination'] = True
    dns = config.setdefault('dns', {})
    add_default_nameservers(dns)
    dns.setdefault('default-nameserver', ['223.5.5.5', '119.29.29.29'])
    dns.setdefault('proxy-server-nameserver', list(DEFAULT_NAMESERVERS[:2]))
    # Use a real configured proxy group, never an interface or an invented node.
    groups = [group for group in config.get('proxy-groups', [])
              if group.get('type') == 'select' and group.get('proxies')]
    if not groups:
        return
    # Prefer the shared upstream selector, not the largest all-nodes leaf (which
    # may be a game/DIRECT group). Custom installations can also use MATCH's group.
    references = {}
    for parent in config.get('proxy-groups', []):
        for name in parent.get('proxies', []):
            references[name] = references.get(name, 0) + 1
    catchall = next((rule.split(',')[1] for rule in reversed(config.get('rules', []))
                     if rule.startswith('MATCH,') and len(rule.split(',')) >= 2), None)
    group = max(groups, key=lambda item: (references.get(item['name'], 0),
                                          item['name'] == catchall))['name']
    resolvers = [server + '#' + group for server in DEFAULT_NAMESERVERS[2:]]
    policy = dns.setdefault('nameserver-policy', {})
    for domain in ('chatgpt.com', 'openai.com', 'oaistatic.com', 'oaiusercontent.com',
                   'claude.ai', 'anthropic.com', 'github.com', 'githubusercontent.com', 'githubassets.com'):
        policy['+.' + domain] = resolvers[:]
