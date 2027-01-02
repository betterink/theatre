#include "Beacon.h"
#include <QtCore/QSysInfo>
#include <QtCore/QtEndian>
#include <QtNetwork/QNetworkDatagram>
#include <QtNetwork/QNetworkInterface>
#include <chrono>
#include "Launcher.h"

namespace {
constexpr quint16 mdns = 5353;
constexpr quint32 ttl = 120;
constexpr quint16 a = 1, ptr = 12, txt = 16, srv = 33;
constexpr int longestJumps = 16;
constexpr std::chrono::seconds joining(5);
const QHostAddress group("224.0.0.251");
const QByteArray service = "_theatre._tcp.local";

template <typename Number> QByteArray number(Number value) {
    QByteArray bytes(sizeof(Number), Qt::Uninitialized);
    qToBigEndian(value, bytes.data());
    return bytes;
}

QByteArray text(const QByteArray &value) {
    return char(value.size()) + value;
}

QByteArray name(const QByteArray &dotted) {
    QByteArray bytes;
    for (const QByteArray &label : dotted.split('.'))
        bytes += text(label);
    return bytes + '\0';
}

QByteArray record(const QByteArray &owner, quint16 type, const QByteArray &data) {
    return name(owner) + number(type) + number(quint16(1)) + number(ttl) + number(quint16(data.size())) + data;
}

// The name at offset, which moves past it. A malformed name ends the packet.
QByteArray readName(const QByteArray &packet, qsizetype &offset) {
    QByteArrayList labels;
    qsizetype at = offset;
    for (int jumps = 0; at < packet.size();) {
        const quint8 length = packet[at];
        if ((length & 0xC0) == 0xC0) {
            if (at + 1 >= packet.size() || ++jumps > longestJumps) break;
            if (jumps == 1) offset = at + 2;
            at = (length & 0x3F) << 8 | quint8(packet[at + 1]);
        } else if (length == 0) {
            if (jumps == 0) offset = at + 1;
            return labels.join('.');
        } else {
            labels << packet.mid(at + 1, length);
            at += 1 + length;
        }
    }
    offset = packet.size();
    return {};
}
} // namespace

Beacon::Beacon(const Launcher &launcher, quint16 port)
    : m_launcher(launcher),
      m_instance(QSysInfo::machineHostName().section('.', 0, 0).toUtf8() + '-' + launcher.id().left(4).toLatin1()),
      m_host("theatre-" + launcher.id().toLatin1() + ".local") {
    m_socket.bind(QHostAddress::AnyIPv4, port, QUdpSocket::ShareAddress | QUdpSocket::ReuseAddressHint);
    connect(&m_socket, &QUdpSocket::readyRead, this, &Beacon::read);
    // Wi-Fi may connect after the host has started.
    connect(&m_joining, &QTimer::timeout, this, &Beacon::join);
    m_joining.start(joining);
    join();
}

void Beacon::join() {
    for (const QNetworkInterface &interface : QNetworkInterface::allInterfaces())
        if (interface.flags().testFlags(QNetworkInterface::IsUp | QNetworkInterface::CanMulticast))
            m_socket.joinMulticastGroup(group, interface);
}

void Beacon::read() {
    while (m_socket.hasPendingDatagrams()) {
        const QNetworkDatagram datagram = m_socket.receiveDatagram();
        const QByteArray query = datagram.data();
        const bool isQuery = query.size() >= 12 && !(query[2] & 0x80);
        const int questions = isQuery ? qFromBigEndian<quint16>(query.constData() + 4) : 0;
        const QByteArray instance = (m_instance + '.' + service).toLower();
        qsizetype offset = 12;
        bool asked = false;
        for (int question = 0; question < questions && offset < query.size(); ++question) {
            const QByteArray wanted = readName(query, offset).toLower();
            offset += 4;
            asked |= wanted == service || wanted == instance || wanted == m_host;
        }
        if (!asked || offset > query.size()) continue;
        for (const QNetworkInterface &interface : QNetworkInterface::allInterfaces()) {
            for (const QNetworkAddressEntry &entry : interface.addressEntries()) {
                const bool reaches = entry.ip().protocol() == QAbstractSocket::IPv4Protocol
                    && datagram.senderAddress().isInSubnet(entry.ip(), entry.prefixLength());
                if (!reaches || !m_launcher.addresses().contains(entry.ip().toString())) continue;
                // A sender on another port is not an mDNS responder and gets its question back.
                const bool legacy = datagram.senderPort() != mdns;
                const QByteArray asking = legacy ? query.mid(12, offset - 12) : QByteArray();
                const QByteArray header = (legacy ? query.left(2) : number(quint16(0))) + number(quint16(0x8400))
                    + number(quint16(legacy ? questions : 0)) + number(quint16(1)) + number(quint16(0))
                    + number(quint16(3));
                const QByteArray reply = header + asking + records(entry.ip());
                m_socket.setMulticastInterface(interface);
                m_socket.writeDatagram(reply, legacy ? datagram.senderAddress() : group,
                                       legacy ? quint16(datagram.senderPort()) : mdns);
            }
        }
    }
}

QByteArray Beacon::records(const QHostAddress &address) const {
    const QByteArray instance = m_instance + '.' + service;
    const QByteArray facts = text("id=" + m_launcher.id().toLatin1()) + text(m_launcher.isOpen() ? "busy=1" : "busy=0");
    return record(service, ptr, name(instance))
        + record(instance, srv, number(quint16(0)) + number(quint16(0)) + number(Launcher::port) + name(m_host))
        + record(instance, txt, facts) + record(m_host, a, number(address.toIPv4Address()));
}
