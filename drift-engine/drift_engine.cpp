// Strict JSON protocol: exactly two arrays, expected and actual, in either order.
#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <iomanip>
#include <iostream>
#include <limits>
#include <numeric>
#include <stdexcept>
#include <string>
#include <vector>

namespace {
constexpr std::size_t max_bins = 4096;
constexpr std::size_t max_bytes = 1024 * 1024;

class Parser {
    const std::string& input;
    std::size_t pos = 0;
    [[noreturn]] static void fail() { throw std::invalid_argument("invalid histogram input"); }
    void whitespace() {
        while (pos < input.size() && (input[pos] == ' ' || input[pos] == '\t' ||
               input[pos] == '\n' || input[pos] == '\r')) ++pos;
    }
    bool take(char c) {
        whitespace();
        if (pos < input.size() && input[pos] == c) { ++pos; return true; }
        return false;
    }
    void require(char c) { if (!take(c)) fail(); }
    bool digit() const { return pos < input.size() && input[pos] >= '0' && input[pos] <= '9'; }
    double number() {
        whitespace();
        const auto begin = pos;
        if (pos < input.size() && input[pos] == '-') ++pos;
        if (!digit()) fail();
        if (input[pos] == '0') ++pos;
        else while (digit()) ++pos;
        if (pos < input.size() && input[pos] == '.') {
            ++pos;
            if (!digit()) fail();
            while (digit()) ++pos;
        }
        if (pos < input.size() && (input[pos] == 'e' || input[pos] == 'E')) {
            ++pos;
            if (pos < input.size() && (input[pos] == '+' || input[pos] == '-')) ++pos;
            if (!digit()) fail();
            while (digit()) ++pos;
        }
        const auto token = input.substr(begin, pos - begin);
        char* end = nullptr;
        const double value = std::strtod(token.c_str(), &end);
        if (end != token.c_str() + token.size() || !std::isfinite(value) || value < 0) fail();
        return value;
    }
    std::vector<double> array() {
        require('[');
        std::vector<double> values;
        do {
            if (values.size() == max_bins) fail();
            values.push_back(number());
        } while (take(','));
        require(']');
        if (std::none_of(values.begin(), values.end(), [](double v) { return v > 0; })) fail();
        return values;
    }
    std::string key() {
        whitespace();
        // Protocol keys are exact ASCII literals; escaped aliases are not accepted.
        for (const std::string name : {"expected", "actual"}) {
            const auto literal = "\"" + name + "\"";
            if (input.compare(pos, literal.size(), literal) == 0) {
                pos += literal.size();
                return name;
            }
        }
        fail();
    }

public:
    explicit Parser(const std::string& source) : input(source) {}
    void parse(std::vector<double>& expected, std::vector<double>& actual) {
        require('{');
        for (int i = 0; i < 2; ++i) {
            if (i) require(',');
            const auto name = key();
            require(':');
            auto& destination = name == "expected" ? expected : actual;
            if (!destination.empty()) fail();
            destination = array();
        }
        require('}');
        whitespace();
        if (pos != input.size() || expected.empty() || expected.size() != actual.size()) fail();
    }
};
// Deployment thresholds: finite, nonnegative; KS cannot exceed one.
double threshold(const char* name, double fallback, double maximum) {
    const char* raw = std::getenv(name);
    if (raw == nullptr) return fallback;
    char* end = nullptr;
    const double value = std::strtod(raw, &end);
    if (end == raw || *end != '\0' || !std::isfinite(value) || value < 0 || value > maximum)
        throw std::invalid_argument("invalid threshold configuration");
    return value;
}
constexpr double epsilon = 1e-6;
} // namespace

int main() {
    std::string input;
    char ch;
    while (std::cin.get(ch)) {
        if (input.size() == max_bytes) {
            std::cout << "{\"error\":\"invalid histogram input\"}\n";
            return 2;
        }
        input.push_back(ch);
    }
    std::vector<double> expected, actual;
    try {
        Parser(input).parse(expected, actual);
    } catch (const std::invalid_argument&) {
        std::cout << "{\"error\":\"invalid histogram input\"}\n";
        return 2;
    }
    double psi_threshold, ks_threshold;
    try {
        psi_threshold = threshold("DRIFT_PSI_THRESHOLD", 0.2, std::numeric_limits<double>::max());
        ks_threshold = threshold("DRIFT_KS_THRESHOLD", 0.1, 1.0);
    } catch (const std::invalid_argument&) {
        std::cout << "{\"error\":\"invalid threshold configuration\"}\n";
        return 3;
    }
    // v2: normalize counts, then smooth probabilities for PSI only.
    const double exp_total = std::accumulate(expected.begin(), expected.end(), 0.0);
    const double act_total = std::accumulate(actual.begin(), actual.end(), 0.0);
    if (!std::isfinite(exp_total) || !std::isfinite(act_total)) {
        std::cout << "{\"error\":\"histogram total out of range\"}\n";
        return 2;
    }
    double psi = 0, ks = 0, exp_cdf = 0, act_cdf = 0;
    for (std::size_t i = 0; i < expected.size(); ++i) {
        const double p = expected[i] / exp_total, q = actual[i] / act_total;
        const double denominator = 1.0 + epsilon * expected.size();
        const double e = (p + epsilon) / denominator, a = (q + epsilon) / denominator;
        psi += (a - e) * (std::log(a) - std::log(e));
        exp_cdf += p;
        act_cdf += q;
        ks = std::max(ks, std::fabs(exp_cdf - act_cdf));
    }
    if (!std::isfinite(psi)) {
        std::cout << "{\"error\":\"histogram score out of range\"}\n";
        return 2;
    }
    ks = std::min(1.0, ks);
    std::cout << std::setprecision(std::numeric_limits<double>::max_digits10)
              << "{\"psi\":" << psi << ",\"ks_stat\":" << ks
              << ",\"contract_version\":2"
              << ",\"psi_threshold\":" << psi_threshold << ",\"ks_threshold\":" << ks_threshold
              << ",\"drift_detected\":" << (psi > psi_threshold || ks > ks_threshold ? "true" : "false")
              << "}\n";
}
